#!/usr/bin/env python3
"""YaxStudio Automated 9:16 Cover Thumbnail Generator (Locked Style A: Editorial Sans + Amber Pill).

Usage:
  python scripts/generate_thumbnail.py ^
    --image assets/images/shot_04.jpg ^
    --out output/thumbnail_9x16.png ^
    --eyebrow "DIARY · FOLLOWERS 312" ^
    --line1 "GARA-GARA FILTER," ^
    --line2 "AKU LUPA" ^
    --highlight "WAJAH ASLIKU." ^
    --sub "Cermin terbaikmu bukan layar..."
"""

from __future__ import annotations

import argparse
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920


def _resolve_font(candidates: list[Path]) -> Path:
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(f"No usable font found in: {candidates}")


FONT_BOLD = _resolve_font([
    Path(r"d:\ANTIGRAVITY\STORY\projects\akun-kedua\assets\fonts\PlusJakartaSans-ExtraBold.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
])
FONT_SEMI = _resolve_font([
    Path(r"d:\ANTIGRAVITY\STORY\projects\akun-kedua\assets\fonts\PlusJakartaSans-Bold.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
])
FONT_MONO = _resolve_font([
    Path(r"d:\ANTIGRAVITY\STORY\projects\akun-kedua\assets\fonts\JetBrainsMono-Medium.ttf"),
    Path(r"C:\Windows\Fonts\consola.ttf"),
    Path(r"C:\Windows\Fonts\segoeui.ttf"),
])


def _measure(text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int, int, int]:
    return ImageDraw.Draw(Image.new("RGBA", (10, 10))).textbbox((0, 0), text, font=font)


def _fit_font(font_path: Path, text: str, max_width: int, start_size: int, min_size: int = 44) -> ImageFont.FreeTypeFont:
    size = start_size
    while size >= min_size:
        f = ImageFont.truetype(str(font_path), size)
        b = _measure(text, f)
        if (b[2] - b[0]) <= max_width:
            return f
        size -= 2
    return ImageFont.truetype(str(font_path), min_size)


def _prepare_canvas(img_path: Path, shift_y_ratio: float = -0.03) -> Image.Image:
    im = Image.open(img_path).convert("RGB")
    iw, ih = im.size
    scale = max(W / iw, H / ih) * 1.04
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - W) // 2
    top = max(0, min(nh - H, (nh - H) // 2 + int(shift_y_ratio * H)))
    im = im.crop((left, top, left + W, top + H))

    arr = np.asarray(im, dtype=np.float32) / 255.0
    arr = np.clip((arr - 0.5) * 1.12 + 0.5, 0.0, 1.0)

    yy, xx = np.mgrid[0:H, 0:W]
    nx = (xx / W - 0.5) * 2.0
    ny = (yy / H - 0.5) * 2.0
    vig = np.clip(1.0 - 0.28 * (nx ** 2 + ny ** 2 * 0.7), 0.55, 1.0)
    arr *= vig[..., None]

    y_norm = yy / float(H)
    bot_scrim = np.clip((y_norm - 0.45) / 0.36, 0.0, 1.0) ** 1.45
    arr *= (1.0 - 0.72 * bot_scrim[..., None])

    top_scrim = np.clip((0.24 - y_norm) / 0.24, 0.0, 1.0) ** 1.5
    arr *= (1.0 - 0.42 * top_scrim[..., None])

    rng = np.random.default_rng(312)
    arr = np.clip(arr + rng.normal(0.0, 0.012, arr.shape), 0.0, 1.0)
    return Image.fromarray((arr * 255).astype(np.uint8), mode="RGB").convert("RGBA")


def _draw_shadow_text(
    canvas: Image.Image,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    shadow_offset: tuple[int, int] = (0, 7),
    shadow_blur: int = 16,
    shadow_alpha: int = 230,
) -> None:
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.text((pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]), text, font=font, fill=(0, 0, 0, shadow_alpha))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
    canvas.alpha_composite(sh)
    ImageDraw.Draw(canvas).text(pos, text, font=font, fill=fill)


def _draw_spaced(
    canvas: Image.Image,
    center_x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: int = 6,
) -> None:
    widths = [_measure(ch, font)[2] - _measure(ch, font)[0] for ch in text]
    total_w = sum(widths) + tracking * max(0, len(text) - 1)
    x = center_x - total_w // 2
    for ch, cw in zip(text, widths):
        _draw_shadow_text(canvas, (x, y), ch, font, fill, shadow_offset=(0, 3), shadow_blur=8, shadow_alpha=180)
        x += cw + tracking


def _parse_hex_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.strip().lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def generate_thumbnail(
    image_path: Path,
    out_path: Path,
    eyebrow: str,
    line1: str,
    line2: str,
    highlight: str,
    sub: str = "",
    accent_hex: str = "#F4B852",
    shift_y: float = -0.03,
) -> Path:
    canvas = _prepare_canvas(image_path, shift_y_ratio=shift_y)
    ar, ag, ab = _parse_hex_rgb(accent_hex)

    f_eyebrow = ImageFont.truetype(str(FONT_MONO), 26)
    f_l1 = _fit_font(FONT_BOLD, line1.upper(), max_width=940, start_size=84)
    f_l2 = _fit_font(FONT_BOLD, line2.upper(), max_width=940, start_size=84) if line2.strip() else None
    f_hi = _fit_font(FONT_BOLD, highlight.upper(), max_width=880, start_size=92)
    f_sub = _fit_font(FONT_SEMI, sub, max_width=920, start_size=30, min_size=22) if sub.strip() else None

    pill_y = 285
    if eyebrow.strip():
        _draw_spaced(canvas, W // 2, pill_y, eyebrow.strip().upper(), f_eyebrow, (235, 228, 214, 235), tracking=6)
        ImageDraw.Draw(canvas).rounded_rectangle(
            [W // 2 - 48, pill_y + 44, W // 2 + 48, pill_y + 48], radius=2, fill=(ar, ag, ab, 230)
        )

    y_cursor = 1175 if f_l2 else 1235
    b1 = _measure(line1.upper(), f_l1)
    w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
    _draw_shadow_text(canvas, ((W - w1) // 2 - b1[0], y_cursor), line1.upper(), f_l1, (246, 243, 236, 255))
    y_cursor += h1 + 26

    if f_l2 and line2.strip():
        b2 = _measure(line2.upper(), f_l2)
        w2, h2 = b2[2] - b2[0], b2[3] - b2[1]
        _draw_shadow_text(canvas, ((W - w2) // 2 - b2[0], y_cursor), line2.upper(), f_l2, (246, 243, 236, 255))
        y_cursor += h2 + 34
    else:
        y_cursor += 12

    kw = highlight.upper()
    bk = _measure(kw, f_hi)
    wk, hk = bk[2] - bk[0], bk[3] - bk[1]
    pad_x, pad_y = 34, 18
    box_l = (W - wk) // 2 - pad_x
    box_r = (W + wk) // 2 + pad_x
    box_t = y_cursor + bk[1] - pad_y
    box_b = y_cursor + bk[3] + pad_y

    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([box_l - 6, box_t - 6, box_r + 6, box_b + 6], radius=22, fill=(ar, ag, ab, 110))
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(radius=22)))

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([box_l, box_t, box_r, box_b], radius=16, fill=(ar, ag, ab, 255))
    draw.text(((W - wk) // 2 - bk[0], y_cursor), kw, font=f_hi, fill=(18, 17, 16, 255))

    if f_sub and sub.strip():
        bs = _measure(sub, f_sub)
        ws = bs[2] - bs[0]
        _draw_shadow_text(
            canvas, ((W - ws) // 2 - bs[0], box_b + 34), sub, f_sub, (226, 222, 214, 225),
            shadow_offset=(0, 4), shadow_blur=10, shadow_alpha=200
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=95)
    print(f"[THUMB OK] {out_path}", flush=True)
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser(description="YaxStudio Style A (Editorial Sans + Amber Pill) 9:16 Cover Generator.")
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--eyebrow", default="DIARY · KALAMANA BERCERITA")
    ap.add_argument("--line1", required=True)
    ap.add_argument("--line2", default="")
    ap.add_argument("--highlight", required=True)
    ap.add_argument("--sub", default="")
    ap.add_argument("--accent", default="#F4B852")
    ap.add_argument("--shift-y", type=float, default=-0.03)
    args = ap.parse_args()
    generate_thumbnail(
        Path(args.image), Path(args.out), args.eyebrow, args.line1, args.line2, args.highlight, args.sub, args.accent, args.shift_y
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
