#!/usr/bin/env python3
"""
YaxStudio (Shuimo 2.5D Studio) - Native Antigravity Video Renderer v2 (Long-Form Ready)
Supports 30s Shorts up to 10+ minute YouTube Long-Form videos via:
  - Multi-core parallel shot rendering (--workers, --fast)
  - Automatic Chapter Chunking (--chunk-size) to prevent RAM/CLI overflow on 60+ shots
  - Scalable master VO audio stitching (unlimited shots)
  - Hybrid Veo MP4 clips + 2.5D Ken Burns/Parallax images + Xuan rice-paper texture
  - PlayRes-aware ASS subtitle overlays (--subtitle-style box|outline|none)
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_CUDA_VENV = Path.home() / ".gemini" / "antigravity" / "scratch" / "yaxstudio-openvoice" / ".venv"


def _maybe_relaunch_cuda_venv() -> None:
    """Auto-relaunch inside the local CUDA .venv if Pillow/NumPy or PyTorch CUDA is missing."""
    if os.environ.get("YAXSTUDIO_RELAUNCHED") == "1":
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        return
    want_cpu_motion = "--gpu-motion" in sys.argv and "cpu" in sys.argv
    need_relaunch = False
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
        if not want_cpu_motion:
            import torch  # noqa: F401
            if not torch.cuda.is_available():
                need_relaunch = True
    except ImportError:
        need_relaunch = True

    if not need_relaunch:
        return

    env_dir = os.environ.get("YAXSTUDIO_OPENVOICE_DIR", "").strip()
    venv_dir = (Path(env_dir) / ".venv") if env_dir else DEFAULT_CUDA_VENV
    venv_py = venv_dir / "Scripts" / "python.exe"
    if not venv_py.exists():
        venv_py = venv_dir / "bin" / "python"
    if venv_py.exists() and venv_py.resolve() != Path(sys.executable).resolve():
        env = dict(os.environ)
        env["YAXSTUDIO_RELAUNCHED"] = "1"
        print(f"[GPU-ENV] Switching to CUDA runtime: {venv_py}")
        rc = subprocess.run([str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]], env=env).returncode
        sys.exit(rc)


_maybe_relaunch_cuda_venv()

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    import torch
    import torch.nn.functional as F
    HAS_CUDA_TORCH = bool(torch.cuda.is_available())
except Exception:
    torch = None
    F = None
    HAS_CUDA_TORCH = False

ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def probe_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ], text=True).strip()
    return float(out)


def run_ffmpeg(cmd: list[str], desc: str) -> None:
    print(f"[FFMPEG] {desc}...")
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        print(proc.stderr[-1500:], file=sys.stderr)
        raise RuntimeError(f"FFmpeg failed during: {desc}")


def probe_video_encoder(requested: str = "auto") -> tuple[str, str]:
    """
    Auto-detect the best working H.264 encoder on this machine:
      1. nvenc  -> h264_nvenc (direct NVIDIA NVENC when driver API matches FFmpeg)
      2. mf_gpu -> h264_mf -hw_encoding true (Windows NVIDIA/Intel/AMD Hardware MFT;
                   works on GTX 1050 Ti / Driver 560.94 even with FFmpeg 9.x!)
      3. cpu    -> libx264 (universal software fallback)
    """
    req = (requested or "auto").lower()
    if req == "cpu":
        return "cpu", "libx264 (CPU)"

    if req in ("auto", "nvenc"):
        p = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1:r=30",
                "-frames:v", "1", "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p", "-f", "null", "-",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if p.returncode == 0:
            return "nvenc", "h264_nvenc (NVIDIA NVENC GPU)"
        if req == "nvenc":
            reason = (p.stderr or "").strip().splitlines()
            short_reason = reason[0] if reason else "probe failed"
            print(f"[WARN] h264_nvenc unavailable ({short_reason}); checking hardware MediaFoundation fallback...")

    if req in ("auto", "nvenc", "mf_gpu"):
        p = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "info",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1:r=30",
                "-frames:v", "1", "-pix_fmt", "nv12",
                "-c:v", "h264_mf", "-hw_encoding", "true", "-rate_control", "quality", "-quality", "80",
                "-f", "null", "-",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if p.returncode == 0:
            m = re.search(r"MFT name:\s*'([^']+)'", p.stderr or "")
            mft_name = m.group(1) if m else "Hardware MFT"
            return "mf_gpu", f"h264_mf ({mft_name})"
        if req == "mf_gpu":
            print("[WARN] h264_mf hardware encoding unavailable; falling back to CPU libx264.")

    return "cpu", "libx264 (CPU)"


def build_video_encode_args(encoder: str, fast: bool, crf: int = 20, final: bool = False) -> tuple[list[str], str]:
    """Return (ffmpeg_video_codec_args, input_pix_fmt) for the resolved encoder."""
    if encoder == "nvenc":
        preset = "p2" if fast else ("p5" if final else "p4")
        return [
            "-c:v", "h264_nvenc", "-preset", preset,
            "-rc", "vbr", "-cq", str(crf), "-b:v", "0", "-pix_fmt", "yuv420p",
        ], "yuv420p"

    if encoder == "mf_gpu":
        quality = "75" if fast else ("82" if final else "78")
        bitrate = "8M" if final else "10M"
        return [
            "-c:v", "h264_mf", "-hw_encoding", "true",
            "-rate_control", "quality", "-quality", quality, "-b:v", bitrate, "-pix_fmt", "nv12",
        ], "nv12"

    preset = "veryfast" if fast else ("medium" if final else "fast")
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"], "yuv420p"


class Cuda25DRenderer:
    """
    GPU-accelerated 2.5D Ken Burns / Parallax renderer using PyTorch CUDA (e.g. GTX 1050 Ti).
    Performs smooth subpixel bilinear zoom/pan, vignette, optional Xuan rice-paper overlay,
    and RGB->NV12 conversion directly on CUDA GPU, then streams raw NV12 frames straight into
    FFmpeg's hardware H.264 encoder (zero CPU zoompan & zero CPU color conversion).
    """

    def __init__(self, width: int, height: int, fps: int, paper_path: Path | None, paper_opacity: float):
        self.width = width
        self.height = height
        self.fps = fps
        self.paper_opacity = float(paper_opacity) if (paper_path is not None and paper_opacity > 0) else 0.0
        self.device = torch.device("cuda")

        yy, xx = torch.meshgrid(
            torch.linspace(-1.0, 1.0, height, device=self.device, dtype=torch.float32),
            torch.linspace(-1.0, 1.0, width, device=self.device, dtype=torch.float32),
            indexing="ij",
        )
        self.base_x = xx.unsqueeze(0)  # (1, H, W)
        self.base_y = yy.unsqueeze(0)

        r2 = (xx * xx + yy * yy) * 0.5
        self.vignette = torch.clamp(
            torch.cos(torch.clamp(r2.sqrt() * (math.pi / 5.0), 0.0, math.pi / 2.0)) ** 4,
            0.35, 1.0,
        ).unsqueeze(0).unsqueeze(0)  # (1, 1, H, W)

        self.paper_tensor = None
        if self.paper_opacity > 0 and paper_path is not None and paper_path.exists():
            p_img = Image.open(paper_path).convert("RGB").resize((width, height), Image.Resampling.BILINEAR)
            self.paper_tensor = (
                torch.from_numpy(np.array(p_img, dtype=np.float32))
                .permute(2, 0, 1).unsqueeze(0).to(self.device)
            )  # [0, 255]

    @staticmethod
    def _rgb255_to_nv12(rgb: "torch.Tensor") -> "torch.Tensor":
        """Convert (B, 3, H, W) float32 [0..255] tensor on CUDA into packed (B, H*3//2, W) uint8 NV12."""
        r = rgb[:, 0, :, :]
        g = rgb[:, 1, :, :]
        b = rgb[:, 2, :, :]
        y = (0.257 * r + 0.504 * g + 0.098 * b + 16.0).clamp(16.0, 235.0).to(torch.uint8)

        r2 = F.avg_pool2d(r.unsqueeze(1), 2).squeeze(1)
        g2 = F.avg_pool2d(g.unsqueeze(1), 2).squeeze(1)
        b2 = F.avg_pool2d(b.unsqueeze(1), 2).squeeze(1)
        u = (-0.148 * r2 - 0.291 * g2 + 0.439 * b2 + 128.0).clamp(16.0, 240.0).to(torch.uint8)
        v = (0.439 * r2 - 0.368 * g2 - 0.071 * b2 + 128.0).clamp(16.0, 240.0).to(torch.uint8)
        uv = torch.stack([u, v], dim=-1).reshape(rgb.shape[0], rgb.shape[2] // 2, rgb.shape[3])
        return torch.cat([y, uv], dim=1).contiguous()

    def render_shot(self, img_src: Path, camera: str, dur: float, out_clip: Path,
                    fast: bool, encoder: str) -> None:
        frames = max(1, int(round(dur * self.fps)))
        scale_mult = 1.25 if fast else 1.5
        sw = int(round(self.width * scale_mult)) // 2 * 2
        sh = int(round(self.height * scale_mult)) // 2 * 2

        pil = Image.open(img_src).convert("RGB")
        pil_aspect = pil.width / max(1, pil.height)
        tgt_aspect = sw / sh
        if pil_aspect > tgt_aspect:
            nh = sh
            nw = int(round(nh * pil_aspect))
        else:
            nw = sw
            nh = int(round(nw / pil_aspect))
        pil = pil.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - sw) // 2
        top = (nh - sh) // 2
        pil = pil.crop((left, top, left + sw, top + sh))

        src = torch.from_numpy(np.array(pil, dtype=np.float32)).permute(2, 0, 1).unsqueeze(0).to(self.device)

        vcodec_args, _ = build_video_encode_args(encoder, fast=fast, crf=20, final=False)
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{self.width}x{self.height}",
            "-r", str(self.fps), "-i", "-",
            "-t", f"{dur:.3f}",
            *vcodec_args, str(out_clip),
        ]
        print(f"[CUDA-2.5D] Rendering {out_clip.name} ({frames}f, {camera}, {encoder})...")
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        batch_size = 8
        try:
            with torch.no_grad():
                for start in range(0, frames, batch_size):
                    end = min(frames, start + batch_size)
                    b = end - start
                    t = torch.arange(start, end, device=self.device, dtype=torch.float32) / max(1, frames)

                    if camera == "slow_dolly_in":
                        z = 1.0 + 0.12 * t
                        cx = torch.zeros_like(t)
                        cy = torch.zeros_like(t)
                    elif camera == "slow_dolly_out":
                        z = 1.14 - 0.12 * t
                        cx = torch.zeros_like(t)
                        cy = torch.zeros_like(t)
                    elif camera == "lateral_pan_right":
                        z = torch.full_like(t, 1.10)
                        cx = (1.0 - 1.0 / z) * (-0.5 + 1.0 * t)
                        cy = torch.zeros_like(t)
                    elif camera == "lateral_pan_left":
                        z = torch.full_like(t, 1.10)
                        cx = (1.0 - 1.0 / z) * (0.5 - 1.0 * t)
                        cy = torch.zeros_like(t)
                    elif camera == "dramatic_push_eyes":
                        z = 1.0 + 0.18 * t
                        cx = torch.zeros_like(t)
                        cy = -0.15 * (1.0 - 1.0 / z)
                    else:
                        z = 1.0 + 0.08 * t
                        cx = torch.zeros_like(t)
                        cy = torch.zeros_like(t)

                    zv = z.view(b, 1, 1)
                    gx = self.base_x / zv + cx.view(b, 1, 1)
                    gy = self.base_y / zv + cy.view(b, 1, 1)
                    grid = torch.stack([gx, gy], dim=-1)  # (b, H, W, 2)

                    out = F.grid_sample(
                        src.expand(b, -1, -1, -1), grid,
                        mode="bilinear", padding_mode="border", align_corners=False,
                    )
                    out = out * self.vignette
                    if self.paper_tensor is not None:
                        out = out * (1.0 - self.paper_opacity) + self.paper_tensor * self.paper_opacity
                    nv12 = self._rgb255_to_nv12(out.clamp(0.0, 255.0))
                    proc.stdin.write(nv12.cpu().numpy().tobytes())
        finally:
            if proc.stdin:
                proc.stdin.close()
        stderr_data = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        del src
        torch.cuda.empty_cache()
        if rc != 0:
            print(stderr_data[-1500:], file=sys.stderr)
            raise RuntimeError(f"CUDA 2.5D FFmpeg pipe failed for {out_clip.name}")


def generate_xuan_paper_texture(width: int, height: int, out_path: Path) -> Path:
    """Create a procedural warm Xuan rice-paper texture for subtle compositing."""
    rng = np.random.default_rng(42)
    base = np.full((height, width, 3), [232, 222, 200], dtype=np.float32)
    grain = rng.normal(0, 10, (height, width, 1)).astype(np.float32)
    h_fibers = rng.normal(0, 4, (height, 1, 1)).astype(np.float32)
    v_fibers = rng.normal(0, 3, (1, width, 1)).astype(np.float32)
    paper = np.clip(base + grain + h_fibers + v_fibers, 0, 255).astype(np.uint8)
    img = Image.fromarray(paper, mode="RGB").filter(ImageFilter.GaussianBlur(radius=0.5))
    img.save(out_path)
    return out_path


def generate_demo_assets(story: dict, width: int, height: int, assets_dir: Path) -> None:
    """Generate procedural ink-wash placeholder artwork so the pipeline can be verified immediately."""
    img_dir = assets_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    palette_map = [
        (36, 138, 122),
        (214, 158, 66),
        (178, 52, 46),
    ]

    for idx, shot in enumerate(story["shots"]):
        out_img = img_dir / f"{shot['id']}.png"
        rng = np.random.default_rng(100 + idx)
        canvas = np.full((height, width, 3), [226, 214, 190], dtype=np.float32)
        canvas += rng.normal(0, 9, (height, width, 1))

        yy, xx = np.mgrid[0:height, 0:width]
        nx, ny = xx / width, yy / height
        ink_mask = np.clip((ny * 0.75 + (1 - nx) * 0.35 - 0.25) * 1.4, 0, 1)
        canvas = canvas * (1 - ink_mask[..., None] * 0.78) + np.array([24, 22, 20]) * (ink_mask[..., None] * 0.78)

        acc = np.array(palette_map[idx % len(palette_map)], dtype=np.float32)
        cx, cy = (0.65 if idx % 3 == 0 else 0.45 if idx % 3 == 1 else 0.5), 0.45
        dist = np.sqrt((nx - cx) ** 2 + (ny - cy) ** 2)
        glow = np.exp(-(dist ** 2) / 0.08)[..., None] * 0.55
        canvas = canvas * (1 - glow) + acc * glow

        pil_img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(pil_img, "RGBA")

        for _ in range(18):
            x0 = int(rng.integers(0, width))
            w_stroke = int(rng.integers(6, 36))
            alpha = int(rng.integers(25, 95))
            draw.rectangle([x0, 0, x0 + w_stroke, height], fill=(18, 16, 15, alpha))

        r = min(width, height) // 5
        px, py = int(cx * width), int(cy * height)
        draw.ellipse([px - r, py - r, px + r, py + r], outline=(15, 14, 14, 210), width=14)
        draw.ellipse([px - r // 2, py - r // 2, px + r // 2, py + r // 2], fill=(20, 18, 18, 175))

        for _ in range(35):
            px_p = int(rng.integers(0, width))
            py_p = int(rng.integers(0, height))
            rx_p = int(rng.integers(4, 18))
            ry_p = int(rng.integers(2, 8))
            draw.ellipse([px_p, py_p, px_p + rx_p, py_p + ry_p], fill=(15, 13, 12, int(rng.integers(120, 230))))

        pil_img = pil_img.filter(ImageFilter.GaussianBlur(radius=0.6))
        pil_img.save(out_img)
        print(f"[DEMO] Created ink-wash frame: {out_img}")


def camera_filter(camera: str, width: int, height: int, fps: int, duration: float, fast: bool = False) -> str:
    """Build smooth 2.5D Ken Burns / Parallax zoompan expression for FFmpeg."""
    frames = max(1, int(round(duration * fps)))
    scale_mult = 1.25 if fast else 2.0
    sw = int(round(width * scale_mult)) // 2 * 2
    sh = int(round(height * scale_mult)) // 2 * 2

    if camera == "slow_dolly_in":
        z_expr = f"1+0.12*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera == "slow_dolly_out":
        z_expr = f"1.14-0.12*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera == "lateral_pan_right":
        z_expr = "1.10"
        x_expr = f"(iw-iw/zoom)*0.25 + (iw-iw/zoom)*0.5*(on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera == "lateral_pan_left":
        z_expr = "1.10"
        x_expr = f"(iw-iw/zoom)*0.75 - (iw-iw/zoom)*0.5*(on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera == "dramatic_push_eyes":
        z_expr = f"1+0.18*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "(ih/2-(ih/zoom/2))*0.85"
    else:
        z_expr = f"1+0.08*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    return (
        f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
        f"crop={sw}:{sh},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
        f"vignette=PI/5"
    )


def format_ass_time(seconds: float) -> str:
    cs = int(round((seconds - math.floor(seconds)) * 100))
    total = int(math.floor(seconds))
    if cs >= 100:
        cs -= 100
        total += 1
    s = total % 60
    m = (total // 60) % 60
    h = total // 3600
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def wrap_ass_text(text: str, max_chars: int) -> str:
    words = text.split()
    lines, cur = [], []
    for w in words:
        if cur and sum(len(x) for x in cur) + len(cur) + len(w) > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return "\\N".join(lines)


def split_vo_chunks(text: str, start: float, end: float, max_chars: int) -> list[tuple[float, float, str]]:
    dur = max(0.8, end - start)
    if len(text) <= max_chars * 2:
        return [(start, end, wrap_ass_text(text, max_chars))]
    mid = len(text) // 2
    split_idx = -1
    for sep in (". ", "... ", ": ", ", "):
        pos = text.find(sep, max(10, mid - 25), min(len(text) - 8, mid + 25))
        if pos != -1:
            split_idx = pos + len(sep)
            break
    if split_idx == -1:
        split_idx = text.rfind(" ", 0, mid + 8)
    if split_idx <= 0:
        return [(start, end, wrap_ass_text(text, max_chars))]
    part1, part2 = text[:split_idx].strip(), text[split_idx:].strip()
    ratio = len(part1) / max(1, len(part1) + len(part2))
    t_mid = start + dur * ratio
    return [
        (start, t_mid - 0.05, wrap_ass_text(part1, max_chars)),
        (t_mid, end, wrap_ass_text(part2, max_chars)),
    ]


def compute_shot_timeline(shot_durations: list[float], xfade_dur: float, chunk_size: int) -> list[float]:
    """Compute exact start timestamp of every clip (index 0 = title card) accounting for chunk boundaries."""
    starts = [0.0]
    for i in range(1, len(shot_durations)):
        # Within a chunk clips overlap by xfade_dur; between chunks they concat cleanly without overlap
        is_chunk_boundary = (i % chunk_size == 0)
        step = shot_durations[i - 1] if is_chunk_boundary else (shot_durations[i - 1] - xfade_dur)
        starts.append(starts[-1] + step)
    return starts


def build_subtitles_ass(story: dict, plat: dict, shot_starts: list[float], out_ass: Path, sub_style_mode: str = "box") -> Path:
    width, height = plat["width"], plat["height"]
    font_size = plat["subtitle_font_size"]
    margin_v = plat["subtitle_margin_v"]
    margin_lr = max(60, int(width * 0.08))
    max_chars = 26 if height > width else 48

    if sub_style_mode == "outline":
        style_line = (
            f"Style: Default,Georgia,{font_size + 4},&H00FAF6EE,&H00FAF6EE,&H000D0B0A,&H80000000,"
            f"-1,0,0,0,100,100,0.8,0,1,4.5,2.5,2,{margin_lr},{margin_lr},{margin_v},1"
        )
    else:
        style_line = (
            f"Style: Default,Georgia,{font_size},&H00F4EFE4,&H00F4EFE4,&H0012100E,&H96000000,"
            f"-1,0,0,0,100,100,0.5,0,3,14,0,2,{margin_lr},{margin_lr},{margin_v},1"
        )

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style_line,
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events = []
    for idx, shot in enumerate(story["shots"], start=1):
        dur = float(shot["duration"])
        start = shot_starts[idx] + 0.25
        end = shot_starts[idx] + dur - 0.35
        chunks = split_vo_chunks(shot["vo_text"].strip(), start, max(start + 0.8, end), max_chars)
        for c_start, c_end, c_text in chunks:
            events.append(
                f"Dialogue: 0,{format_ass_time(c_start)},{format_ass_time(c_end)},Default,,0,0,0,,{{\\fad(180,180)}}{c_text}"
            )

    out_ass.write_text("\n".join(header + events) + "\n", encoding="utf-8")
    return out_ass


def stitch_chunk(clips: list[Path], durations: list[float], xfade_dur: float, out_path: Path,
                 fast: bool, encoder: str = "cpu") -> Path:
    if len(clips) == 1:
        run_ffmpeg(["ffmpeg", "-y", "-i", str(clips[0]), "-c", "copy", str(out_path)], f"Copy single clip chunk {out_path.name}")
        return out_path

    inputs = []
    for c in clips:
        inputs.extend(["-i", str(c)])

    filter_parts = []
    prev_label = "[0:v]"
    offset = durations[0] - xfade_dur
    for i in range(1, len(clips)):
        out_label = f"[v{i}]" if i < len(clips) - 1 else "[vout]"
        trans = "radial" if i == 1 else ("smoothleft" if i % 2 == 0 else "dissolve")
        filter_parts.append(f"{prev_label}[{i}:v]xfade=transition={trans}:duration={xfade_dur}:offset={offset:.3f}{out_label}")
        prev_label = out_label
        offset += durations[i] - xfade_dur

    vcodec_args, _ = build_video_encode_args(encoder, fast=fast, crf=19, final=False)
    run_ffmpeg([
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]", *vcodec_args,
        str(out_path)
    ], f"Stitch chunk {out_path.name} ({len(clips)} clips, {encoder})")
    return out_path


def build_master_vo_audio(story: dict, assets_dir: Path, shot_starts: list[float], total_duration: float, work_dir: Path) -> Path | None:
    """Build a single scalable WAV master track for unlimited shots (prevents amix CLI/RAM overflow)."""
    vo_entries = []
    for idx, shot in enumerate(story["shots"], start=1):
        for ext in (".mp3", ".wav", ".m4a"):
            cand = assets_dir / "audio" / f"{shot['id']}{ext}"
            if cand.exists():
                vo_entries.append((idx, shot["id"], cand, shot_starts[idx]))
                break

    if not vo_entries:
        return None

    # Create padded individual WAV slots and concat cleanly
    slot_files = []
    audio_tmp = work_dir / "_vo_slots"
    audio_tmp.mkdir(parents=True, exist_ok=True)

    # Leading silence up to first VO
    cursor = 0.0
    for n, (idx, sid, vo_path, target_start) in enumerate(vo_entries):
        gap = max(0.0, target_start - cursor)
        if gap > 0.02:
            sil_wav = audio_tmp / f"{n:03d}_gap.wav"
            run_ffmpeg([
                "ffmpeg", "-y", "-f", "lavfi", "-t", f"{gap:.3f}",
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-c:a", "pcm_s16le", str(sil_wav)
            ], f"Pad VO silence ({gap:.2f}s)")
            slot_files.append(sil_wav)
            cursor += gap

        vo_wav = audio_tmp / f"{n:03d}_{sid}.wav"
        # Trim slightly if VO somehow exceeds next slot start
        max_len = (vo_entries[n + 1][3] - cursor - 0.05) if n + 1 < len(vo_entries) else (total_duration - cursor)
        max_len = max(0.5, max_len)
        run_ffmpeg([
            "ffmpeg", "-y", "-i", str(vo_path), "-t", f"{max_len:.3f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(vo_wav)
        ], f"Normalize VO {sid}")
        slot_files.append(vo_wav)
        cursor += probe_duration(vo_wav)

    if total_duration - cursor > 0.05:
        tail_wav = audio_tmp / "999_tail.wav"
        run_ffmpeg([
            "ffmpeg", "-y", "-f", "lavfi", "-t", f"{total_duration - cursor:.3f}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-c:a", "pcm_s16le", str(tail_wav)
        ], "Pad trailing VO silence")
        slot_files.append(tail_wav)

    concat_list = audio_tmp / "vo_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in slot_files) + "\n",
        encoding="utf-8"
    )
    master_wav = work_dir / "vo_master.wav"
    run_ffmpeg([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(master_wav)
    ], f"Assemble master VO track ({len(vo_entries)} clips)")
    return master_wav


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def find_shot_image(assets_dir: Path, sid: str) -> Path | None:
    for ext in IMAGE_EXTS:
        cand = assets_dir / "images" / f"{sid}{ext}"
        if cand.exists():
            return cand
    return None


def resolve_style_overlay(story: dict) -> tuple[str, bool, float]:
    style_key = story.get("visual_style") or "shuimo_ink_wash"
    styles_path = ROOT / "config" / "visual_styles.json"
    if styles_path.exists():
        styles = load_json(styles_path)
        spec = styles.get(style_key) or styles.get("shuimo_ink_wash") or {}
        use_paper = bool(spec.get("paper_overlay", style_key in ("shuimo_ink_wash", "minimalist_sketch_explainer")))
        opacity = float(spec.get("paper_opacity", 0.12 if use_paper else 0.0))
        return style_key, use_paper, opacity
    return style_key, True, 0.12


def render_single_shot(idx: int, shot: dict, assets_dir: Path, work_dir: Path, paper_path: Path | None,
                       paper_opacity: float, width: int, height: int, fps: int, fast: bool,
                       encoder: str = "cpu", cuda_renderer: Cuda25DRenderer | None = None) -> tuple[int, Path, float]:
    sid = shot["id"]
    dur = float(shot["duration"])
    clip_src = assets_dir / "clips" / f"{sid}.mp4"
    out_clip = work_dir / f"{idx:03d}_{sid}.mp4"
    vcodec_args, out_pix_fmt = build_video_encode_args(encoder, fast=fast, crf=20, final=False)
    use_paper = paper_path is not None and paper_opacity > 0

    if clip_src.exists():
        base_chain = (
            f"[0:v]tpad=stop_mode=clone:stop_duration=10,"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps}"
        )
        if use_paper:
            clip_alpha = round(max(0.02, paper_opacity * 0.85), 3)
            vf = (
                f"{base_chain},vignette=PI/5[base];"
                f"[1:v]format=rgba,colorchannelmixer=aa={clip_alpha}[paper];"
                f"[base][paper]overlay=0:0:shortest=1,format={out_pix_fmt}[v]"
            )
            run_ffmpeg([
                "ffmpeg", "-y", "-i", str(clip_src),
                "-loop", "1", "-t", str(dur), "-i", str(paper_path),
                "-filter_complex", vf, "-map", "[v]", "-t", str(dur),
                *vcodec_args, str(out_clip)
            ], f"Process animated clip {sid} (paper overlay, {encoder})")
        else:
            vf = f"{base_chain},format={out_pix_fmt}[v]"
            run_ffmpeg([
                "ffmpeg", "-y", "-i", str(clip_src),
                "-filter_complex", vf, "-map", "[v]", "-t", str(dur),
                *vcodec_args, str(out_clip)
            ], f"Process animated clip {sid} (clean, {encoder})")
    else:
        img_src = find_shot_image(assets_dir, sid)
        if img_src is None:
            raise FileNotFoundError(
                f"Missing asset for {sid}. Put image (.png/.jpg/.webp) in {assets_dir / 'images'} or video at {clip_src} (or run with --demo)."
            )
        if cuda_renderer is not None:
            cuda_renderer.render_shot(
                img_src, shot.get("camera", "slow_dolly_in"), dur, out_clip, fast=fast, encoder=encoder
            )
            return idx, out_clip, dur

        cam_vf = camera_filter(shot.get("camera", "slow_dolly_in"), width, height, fps, dur, fast=fast)
        if use_paper:
            vf = (
                f"[0:v]{cam_vf}[base];"
                f"[1:v]format=rgba,colorchannelmixer=aa={paper_opacity:.3f}[paper];"
                f"[base][paper]overlay=0:0:shortest=1,format={out_pix_fmt}[v]"
            )
            run_ffmpeg([
                "ffmpeg", "-y", "-i", str(img_src),
                "-loop", "1", "-t", str(dur), "-i", str(paper_path),
                "-filter_complex", vf, "-map", "[v]", "-t", str(dur),
                *vcodec_args, str(out_clip)
            ], f"Render 2.5D shot {sid} (paper overlay, {encoder})")
        else:
            vf = f"[0:v]{cam_vf},format={out_pix_fmt}[v]"
            run_ffmpeg([
                "ffmpeg", "-y", "-i", str(img_src),
                "-filter_complex", vf, "-map", "[v]", "-t", str(dur),
                *vcodec_args, str(out_clip)
            ], f"Render 2.5D shot {sid} (clean, {encoder})")

    return idx, out_clip, dur


def render_project(storyboard_path: Path, assets_dir: Path, out_mp4: Path,
                   demo: bool = False, reuse_video: bool = False, subtitle_style: str = "box",
                   workers: int = 2, chunk_size: int = 10, fast: bool = True,
                   encoder: str = "auto", gpu_motion: str = "auto") -> Path:
    presets = load_json(ROOT / "config" / "presets.json")
    story = load_json(storyboard_path)

    resolved_encoder, encoder_label = probe_video_encoder(encoder)
    use_cuda_motion = HAS_CUDA_TORCH and (gpu_motion in ("auto", "cuda"))
    gpu_name = torch.cuda.get_device_name(0) if use_cuda_motion else "CPU zoompan"
    print(f"[ENCODER] Video: {resolved_encoder} ({encoder_label}) | 2.5D Motion: {'CUDA (' + gpu_name + ')' if use_cuda_motion else 'CPU'} | fast={fast}")

    platform_key = story.get("platform", "youtube_16_9")
    plat = presets["platforms"][platform_key]
    width, height, fps = plat["width"], plat["height"], plat["fps"]

    work_dir = out_mp4.parent / "_build"
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    title_dur = 2.2
    xfade_dur = 0.85
    merged_video = work_dir / "merged_video.mp4"
    shot_durations = [title_dur] + [float(s["duration"]) for s in story["shots"]]
    shot_starts = compute_shot_timeline(shot_durations, xfade_dur, chunk_size)

    if reuse_video and merged_video.exists():
        print(f"[REUSE] Using existing merged video: {merged_video}")
        total_duration = probe_duration(merged_video)
    else:
        if demo:
            generate_demo_assets(story, width, height, assets_dir)

        style_key, use_paper, paper_opacity = resolve_style_overlay(story)
        print(f"[STYLE] visual_style={style_key} | paper_overlay={use_paper} (opacity={paper_opacity:.2f})")
        paper_path = generate_xuan_paper_texture(width, height, work_dir / "xuan_paper.png") if use_paper else None

        # 1. Create Cross-Platform Black Title Card
        title_img = Image.new("RGB", (width, height), (8, 8, 8))
        draw = ImageDraw.Draw(title_img)
        title_text = story.get("project_title", "Untitled")
        ep_text = f"= {story.get('episode_label', 'Episode 1')} ="
        font_candidates = [
            "C:/Windows/Fonts/georgia.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        ]
        font_lg = font_sm = None
        for fp in font_candidates:
            if Path(fp).exists():
                font_lg = ImageFont.truetype(fp, max(38, width // 26))
                font_sm = ImageFont.truetype(fp, max(24, width // 42))
                break
        if font_lg is None:
            font_lg = ImageFont.load_default()
            font_sm = ImageFont.load_default()

        tb = draw.textbbox((0, 0), title_text, font=font_lg)
        draw.text(((width - (tb[2] - tb[0])) // 2, int(height * 0.42)), title_text, fill=(242, 236, 224), font=font_lg)
        eb = draw.textbbox((0, 0), ep_text, font=font_sm)
        draw.text(((width - (eb[2] - eb[0])) // 2, int(height * 0.54)), ep_text, fill=(205, 195, 175), font=font_sm)
        title_png = work_dir / "title_card.png"
        title_img.save(title_png)

        title_clip = work_dir / "000_title.mp4"
        title_vcodec, title_pix = build_video_encode_args(resolved_encoder, fast=fast, crf=20, final=False)
        run_ffmpeg([
            "ffmpeg", "-y", "-loop", "1", "-t", str(title_dur), "-i", str(title_png),
            "-vf", f"fade=t=in:st=0:d=0.6,fps={fps},format={title_pix}",
            *title_vcodec, str(title_clip)
        ], f"Render Title Card ({resolved_encoder})")

        # 2. GPU CUDA or Parallel Multi-Core Shot Rendering
        rendered_map: dict[int, Path] = {0: title_clip}
        if use_cuda_motion:
            cuda_renderer = Cuda25DRenderer(width, height, fps, paper_path, paper_opacity)
            print(f"[GPU-PIPELINE] Rendering {len(story['shots'])} shots on CUDA ({gpu_name}) -> {resolved_encoder}...")
            for idx, shot in enumerate(story["shots"], start=1):
                _, clip_path, _ = render_single_shot(
                    idx, shot, assets_dir, work_dir, paper_path,
                    paper_opacity, width, height, fps, fast, resolved_encoder,
                    cuda_renderer=cuda_renderer,
                )
                rendered_map[idx] = clip_path
            del cuda_renderer
            torch.cuda.empty_cache()
        else:
            print(f"[PARALLEL] Rendering {len(story['shots'])} shots with workers={workers}, fast={fast}, encoder={resolved_encoder}...")
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futures = [
                    pool.submit(
                        render_single_shot, idx, shot, assets_dir, work_dir, paper_path,
                        paper_opacity, width, height, fps, fast, resolved_encoder, None
                    )
                    for idx, shot in enumerate(story["shots"], start=1)
                ]
                for fut in as_completed(futures):
                    idx, clip_path, _ = fut.result()
                    rendered_map[idx] = clip_path

        shot_clips = [rendered_map[i] for i in range(len(shot_durations))]

        # 3. Chapter Chunking Stitch (safe for 60+ shots / 10+ minute videos)
        if len(shot_clips) <= chunk_size:
            stitch_chunk(shot_clips, shot_durations, xfade_dur, merged_video, fast, resolved_encoder)
        else:
            chunk_files = []
            for c_idx, start_i in enumerate(range(0, len(shot_clips), chunk_size)):
                sub_clips = shot_clips[start_i:start_i + chunk_size]
                sub_durs = shot_durations[start_i:start_i + chunk_size]
                c_out = work_dir / f"chunk_{c_idx:02d}.mp4"
                stitch_chunk(sub_clips, sub_durs, xfade_dur, c_out, fast, resolved_encoder)
                chunk_files.append(c_out)

            concat_txt = work_dir / "chunks_concat.txt"
            concat_txt.write_text(
                "\n".join(f"file '{p.resolve().as_posix()}'" for p in chunk_files) + "\n",
                encoding="utf-8"
            )
            run_ffmpeg([
                "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c", "copy", str(merged_video)
            ], f"Concat {len(chunk_files)} chapters into master video")

        total_duration = probe_duration(merged_video)

    # 4. PlayRes-aware ASS Subtitles + Scalable Master VO + Optional BGM
    bgm_path_str = story.get("audio", {}).get("bgm_path", "")
    bgm_file = Path(bgm_path_str) if bgm_path_str else None
    has_bgm = bgm_file is not None and bgm_file.exists()

    master_vo = build_master_vo_audio(story, assets_dir, shot_starts, total_duration, work_dir)

    final_vcodec, final_pix = build_video_encode_args(resolved_encoder, fast=fast, crf=18, final=True)
    cmd = ["ffmpeg", "-y", "-i", str(merged_video)]
    if subtitle_style == "none":
        fc_parts = [f"[0:v]format={final_pix}[vsub]"]
    else:
        ass_path = build_subtitles_ass(story, plat, shot_starts, work_dir / "subtitles.ass", sub_style_mode=subtitle_style)
        ass_escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
        fc_parts = [f"[0:v]ass='{ass_escaped}',format={final_pix}[vsub]"]

    if not has_bgm and master_vo is None:
        cmd.extend(["-f", "lavfi", "-t", f"{total_duration:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vsub]", "-map", "1:a",
            *final_vcodec,
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(out_mp4)
        ])
    elif master_vo is not None and not has_bgm:
        cmd.extend(["-i", str(master_vo)])
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vsub]", "-map", "1:a",
            *final_vcodec,
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total_duration:.2f}", "-movflags", "+faststart",
            str(out_mp4)
        ])
    elif has_bgm and master_vo is None:
        bgm_vol = story.get("audio", {}).get("bgm_volume_db", -16)
        cmd.extend(["-stream_loop", "-1", "-t", f"{total_duration:.2f}", "-i", str(bgm_file)])
        fc_parts.append(f"[1:a]volume={bgm_vol}dB[aout]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vsub]", "-map", "[aout]",
            *final_vcodec,
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total_duration:.2f}", "-movflags", "+faststart",
            str(out_mp4)
        ])
    else:
        bgm_vol = story.get("audio", {}).get("bgm_volume_db", -16)
        cmd.extend(["-i", str(master_vo), "-stream_loop", "-1", "-t", f"{total_duration:.2f}", "-i", str(bgm_file)])
        fc_parts.append(f"[2:a]volume={bgm_vol}dB[bgm]")
        fc_parts.append("[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vsub]", "-map", "[aout]",
            *final_vcodec,
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total_duration:.2f}", "-movflags", "+faststart",
            str(out_mp4)
        ])

    run_ffmpeg(cmd, f"Burn subtitles, mix audio, and export final MP4 ({resolved_encoder})")
    print(f"\n[DONE] Final video rendered: {out_mp4}")
    return out_mp4


def main():
    parser = argparse.ArgumentParser(description="Render YaxStudio 2.5D Ink-Wash video (Shorts to 10+ min Long-Form).")
    parser.add_argument("--storyboard", default=str(ROOT / "project" / "storyboard.json"))
    parser.add_argument("--assets", default=str(ROOT / "assets"))
    parser.add_argument("--out", default=str(ROOT / "output" / "final_shuimo.mp4"))
    parser.add_argument("--demo", action="store_true", help="Auto-generate demo ink-wash artwork and render.")
    parser.add_argument("--reuse-video", action="store_true", help="Reuse cached merged_video.mp4 and only re-burn subtitles/audio.")
    parser.add_argument("--subtitle-style", default="box", choices=["box", "outline", "none"], help="Subtitle overlay style.")
    parser.add_argument("--workers", type=int, default=2, help="Parallel shot render workers (default 2, ideal for i3/laptop).")
    parser.add_argument("--chunk-size", type=int, default=10, help="Shots per chapter chunk for xfade stitching (default 10).")
    parser.add_argument("--fast", action="store_true", default=True, help="Fast GPU-first render mode (default: enabled). Pass --no-fast for slower 2x oversampling.")
    parser.add_argument("--no-fast", dest="fast", action="store_false", help="Disable fast mode (higher oversampling, slower).")
    parser.add_argument(
        "--encoder",
        default="auto",
        choices=["auto", "nvenc", "mf_gpu", "cpu"],
        help="Video encoder: auto (nvenc -> mf_gpu NVIDIA MFT -> cpu), nvenc, mf_gpu, or cpu (libx264).",
    )
    parser.add_argument(
        "--gpu-motion",
        default="auto",
        choices=["auto", "cuda", "cpu"],
        help="2.5D Ken Burns/Parallax engine: auto (PyTorch CUDA GPU if available), cuda, or cpu (FFmpeg zoompan).",
    )
    args = parser.parse_args()
    render_project(
        Path(args.storyboard), Path(args.assets), Path(args.out),
        demo=args.demo, reuse_video=args.reuse_video, subtitle_style=args.subtitle_style,
        workers=args.workers, chunk_size=args.chunk_size, fast=args.fast,
        encoder=args.encoder, gpu_motion=args.gpu_motion,
    )


if __name__ == "__main__":
    main()
