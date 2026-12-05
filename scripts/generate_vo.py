#!/usr/bin/env python3
"""
Shuimo 2.5D Studio (YaxStudio) - Multi-Engine Local Voice-Over Generator
Supports 4 zero-extra-cost VO engines with automatic storyboard.json duration syncing:
  1. edge_tts        - Fast standard Microsoft Neural TTS (10 presets)
  2. studio_vo       - Multilingual V2 + Dramatic Pacing + Broadcast Mastering (8 presets)
  3. openvoice_lib   - Local NVIDIA GPU Voice Library (10 Indonesian personas + --blend mixer)
  4. openvoice_clone - Local NVIDIA GPU Zero-Shot Voice Cloning from 5-15s reference audio
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OPENVOICE_DIR = Path.home() / ".gemini" / "antigravity" / "scratch" / "yaxstudio-openvoice"

VOICE_PRESETS = {
    "id_male_epic": {
        "voice": "id-ID-ArdiNeural",
        "rate": "-8%",
        "pitch": "-6Hz",
        "label": "Indonesia Pria Bariton Epik (Rekomendasi Shuimo)",
    },
    "id_male_doc": {
        "voice": "id-ID-ArdiNeural",
        "rate": "-3%",
        "pitch": "-3Hz",
        "label": "Indonesia Pria Dokumenter Tenang (YouTube 10 Menit)",
    },
    "id_male_fast": {
        "voice": "id-ID-ArdiNeural",
        "rate": "+7%",
        "pitch": "+1Hz",
        "label": "Indonesia Pria Energik & Cepat (Shorts/Explainer)",
    },
    "id_female_calm": {
        "voice": "id-ID-GadisNeural",
        "rate": "-6%",
        "pitch": "-2Hz",
        "label": "Indonesia Wanita Tenang / Puitis",
    },
    "multi_andrew": {
        "voice": "en-US-AndrewMultilingualNeural",
        "rate": "-5%",
        "pitch": "-4Hz",
        "label": "Multilingual Pria Hangat & Berwibawa (Bisa Bahasa Indonesia)",
    },
    "multi_brian": {
        "voice": "en-US-BrianMultilingualNeural",
        "rate": "-2%",
        "pitch": "-2Hz",
        "label": "Multilingual Pria Kasual & Tulus (Bisa Bahasa Indonesia)",
    },
    "multi_ava": {
        "voice": "en-US-AvaMultilingualNeural",
        "rate": "-4%",
        "pitch": "-1Hz",
        "label": "Multilingual Wanita Ekspresif & Lembut (Bisa Bahasa Indonesia)",
    },
    "multi_emma": {
        "voice": "en-US-EmmaMultilingualNeural",
        "rate": "+0%",
        "pitch": "+0Hz",
        "label": "Multilingual Wanita Jernih & Conversational (Bisa Bahasa Indonesia)",
    },
    "en_male_epic": {
        "voice": "en-US-AndrewMultilingualNeural",
        "rate": "-8%",
        "pitch": "-6Hz",
        "label": "English Deep Cinematic Narrator",
    },
    "zh_male_epic": {
        "voice": "zh-CN-YunxiNeural",
        "rate": "-8%",
        "pitch": "-4Hz",
        "label": "Mandarin Storytelling Narrator (Guofeng)",
    },
}

STUDIO_VO_PRESETS = {
    "andrew_warm": "Pria   | Andrew — Warm Cinematic Storyteller [Storytelling/Epik/Biografi]",
    "brian_calm": "Pria   | Brian — Calm, Clear & Intimate [Reflektif/Filosofi/Dokumenter]",
    "florian_deep": "Pria   | Florian — Deep, Calm & Mysterious [Misteri/Dark Doc/Epik]",
    "remy_expressive": "Pria   | Remy — Expressive & Smooth Narrator [Narasi Ekspresif/YouTube]",
    "ava_storyteller": "Wanita | Ava — Warm, Expressive Storyteller [Storytelling Hangat/Edukasi]",
    "vivienne_elegant": "Wanita | Vivienne — Calm, Poetic & Soothing [Puitis/Dokumenter/TV VO]",
    "emma_creator": "Wanita | Emma — Bright, Clear & Conversational [Reels/TikTok/Explainer]",
    "seraphina_chill": "Wanita | Seraphina — Clear, Calm & Mysterious [Misteri/Dokumenter Tenang]",
}

OPENVOICE_LIB_PRESETS = {
    "brahma_gravelly": "Pria   | Brahma — Calm, Breathy & Gravelly [Epik/Shuimo/Narasi Dalam]",
    "senja_misterius": "Pria   | Senja — Mysterious, Clear & Chilling [Horor/Misteri/Dark Doc]",
    "darma_hangat": "Pria   | Darma — Warm, Calm & Clear [Storyteller/Biografi/Filosofi]",
    "bima_ekspresif": "Pria   | Bima — Warm, Expressive & Welcoming [Narasi Ekspresif/YouTube]",
    "satria_diplomatik": "Pria   | Satria — Professional, Calm & Diplomatic [Dokumenter/Bisnis]",
    "raka_kreator": "Pria   | Raka — Young Social Media Creator [Reels/TikTok/Explainer]",
    "aruna_tv": "Wanita | Aruna — National TV VO & Documentary [Berita/Dokumenter/Formal]",
    "kirana_edukator": "Wanita | Kirana — Warm Educator & Storyteller [Edukasi/Storytelling]",
    "laras_tenang": "Wanita | Laras — Calm, Soothing & Clear [Puitis/Reflektif/Tenang]",
    "ceria_dongeng": "Wanita | Ceria — Youthful & Kids Storyteller [Dongeng/Ceria]",
}


def resolve_openvoice_dir(custom_dir: str = "") -> Path:
    if custom_dir:
        return Path(custom_dir).expanduser().resolve()
    env_dir = os.environ.get("YAXSTUDIO_OPENVOICE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return DEFAULT_OPENVOICE_DIR.resolve()


def resolve_openvoice_python(runtime_dir: Path) -> Path:
    win_py = runtime_dir / ".venv" / "Scripts" / "python.exe"
    if win_py.exists():
        return win_py
    unix_py = runtime_dir / ".venv" / "bin" / "python"
    if unix_py.exists():
        return unix_py
    return Path(sys.executable)


def get_audio_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


async def synth_shot(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await communicate.save(str(out_mp3))


async def generate_all_vo(storyboard_path: Path, assets_dir: Path, preset_key: str, sync_duration: bool) -> None:
    if preset_key not in VOICE_PRESETS:
        raise ValueError(f"Unknown edge_tts voice preset '{preset_key}'. Choices: {list(VOICE_PRESETS.keys())}")

    preset = VOICE_PRESETS[preset_key]
    story = json.loads(storyboard_path.read_text(encoding="utf-8"))
    audio_dir = assets_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    print(f"[VO:edge_tts] Using preset: {preset_key} ({preset['label']})")
    updated = False

    for shot in story["shots"]:
        sid = shot["id"]
        text = shot.get("vo_text", "").strip()
        if not text:
            continue
        out_mp3 = audio_dir / f"{sid}.mp3"
        await synth_shot(text, preset["voice"], preset["rate"], preset["pitch"], out_mp3)
        dur = get_audio_duration(out_mp3)
        print(f"  [OK] {sid}.mp3 ({dur:.2f}s) -> {out_mp3}")

        if sync_duration:
            recommended = round(max(float(shot["duration"]), dur + 1.4), 1)
            if recommended > float(shot["duration"]):
                shot["duration"] = recommended
                updated = True

    if sync_duration and updated:
        storyboard_path.write_text(json.dumps(story, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[SYNC] Updated shot durations in {storyboard_path} to fit VO timing cleanly.")


def resolve_engine(args) -> str:
    if args.engine != "auto":
        return args.engine
    if args.ref_audio:
        return "openvoice_clone"
    if args.blend:
        return "openvoice_lib"
    if args.voice in STUDIO_VO_PRESETS:
        return "studio_vo"
    if args.voice in OPENVOICE_LIB_PRESETS:
        return "openvoice_lib"
    return "edge_tts"


def print_presets(engine_filter: str) -> None:
    if engine_filter in ("auto", "edge_tts"):
        print("\n=== [1] edge_tts (Standard Fast Neural VO — 10 Presets) ===")
        for idx, (k, v) in enumerate(VOICE_PRESETS.items(), start=1):
            print(f"{idx:2d}. {k:17s} | {v['label']} ({v['voice']})")

    if engine_filter in ("auto", "studio_vo"):
        print("\n=== [2] studio_vo (Clean Broadcast Mastering + Dramatic Pacing — 8 Presets) ===")
        for idx, (k, label) in enumerate(STUDIO_VO_PRESETS.items(), start=1):
            print(f"{idx:2d}. {k:17s} | {label}")

    if engine_filter in ("auto", "openvoice_lib"):
        print("\n=== [3] openvoice_lib (Local NVIDIA GPU OpenVoice v2 Personas — 10 Presets + --blend) ===")
        for idx, (k, label) in enumerate(OPENVOICE_LIB_PRESETS.items(), start=1):
            print(f"{idx:2d}. {k:17s} | {label}")
        print("    Tip: Blend voices with --engine openvoice_lib --blend \"brahma_gravelly:0.6+darma_hangat:0.4\"")

    if engine_filter in ("auto", "openvoice_clone"):
        print("\n=== [4] openvoice_clone (Local NVIDIA GPU Zero-Shot Voice Cloning) ===")
        print("    Usage: --engine openvoice_clone --ref-audio \"path\\to\\sample.wav\" --base-voice id_male_epic [--tau 0.35]")


def run_openvoice_delegate(engine: str, args) -> int:
    runtime_dir = resolve_openvoice_dir(args.openvoice_dir)
    if not runtime_dir.exists():
        print(
            f"[ERROR] yaxstudio-openvoice runtime not found at: {runtime_dir}\n"
            "Set --openvoice-dir or YAXSTUDIO_OPENVOICE_DIR to point to your OpenVoice installation.",
            file=sys.stderr,
        )
        return 1

    py_exe = resolve_openvoice_python(runtime_dir)
    storyboard = str(Path(args.storyboard).resolve())
    assets = str(Path(args.assets).resolve())

    if engine == "studio_vo":
        voice = args.voice or "andrew_warm"
        if voice not in STUDIO_VO_PRESETS:
            print(f"[ERROR] Unknown studio_vo voice '{voice}'. Run --list-presets --engine studio_vo.", file=sys.stderr)
            return 2
        cmd = [
            str(py_exe), str(runtime_dir / "studio_vo.py"),
            "--voice", voice,
            "--storyboard", storyboard,
            "--assets", assets,
        ]
        if args.rate:
            cmd += ["--rate", args.rate]
        if args.pitch:
            cmd += ["--pitch", args.pitch]
        if args.no_master:
            cmd.append("--no-master")
        if args.no_sync:
            cmd.append("--no-sync")

    elif engine == "openvoice_lib":
        voice = args.voice or "brahma_gravelly"
        if not args.blend and voice not in OPENVOICE_LIB_PRESETS:
            print(f"[ERROR] Unknown openvoice_lib voice '{voice}'. Run --list-presets --engine openvoice_lib.", file=sys.stderr)
            return 2
        cmd = [
            str(py_exe), str(runtime_dir / "voice_library.py"),
            "--storyboard", storyboard,
            "--assets", assets,
        ]
        if args.blend:
            cmd += ["--blend", args.blend]
        else:
            cmd += ["--voice", voice]
        if args.base_voice:
            cmd += ["--base-voice", args.base_voice]
        if args.rate:
            cmd += ["--rate", args.rate]
        if args.pitch:
            cmd += ["--pitch", args.pitch]
        if args.tau is not None:
            cmd += ["--tau", str(args.tau)]
        if args.device:
            cmd += ["--device", args.device]
        if args.no_sync:
            cmd.append("--no-sync")

    elif engine == "openvoice_clone":
        if not args.ref_audio:
            print("[ERROR] --ref-audio is required for --engine openvoice_clone.", file=sys.stderr)
            return 2
        base_voice = args.base_voice or "id_male_epic"
        cmd = [
            str(py_exe), str(runtime_dir / "clone_openvoice.py"),
            "--ref-audio", str(Path(args.ref_audio).resolve()),
            "--base-voice", base_voice,
            "--storyboard", storyboard,
            "--assets", assets,
        ]
        if args.tau is not None:
            cmd += ["--tau", str(args.tau)]
        if args.device:
            cmd += ["--device", args.device]
        if args.no_sync:
            cmd.append("--no-sync")
    else:
        print(f"[ERROR] Unsupported delegated engine: {engine}", file=sys.stderr)
        return 2

    print(f"[VO:{engine}] Delegating to {Path(cmd[1]).name} via {py_exe}")
    return subprocess.run(cmd).returncode


def main() -> None:
    parser = argparse.ArgumentParser(
        description="YaxStudio Multi-Engine VO Generator (edge_tts, studio_vo, openvoice_lib, openvoice_clone)."
    )
    parser.add_argument("--storyboard", default=str(ROOT / "project" / "storyboard.json"))
    parser.add_argument("--assets", default=str(ROOT / "assets"))
    parser.add_argument(
        "--engine",
        default="auto",
        choices=["auto", "edge_tts", "studio_vo", "openvoice_lib", "openvoice_clone"],
        help="VO engine to use (default: auto-detect from --voice/--blend/--ref-audio, else edge_tts).",
    )
    parser.add_argument(
        "--voice",
        default="",
        help="Voice preset ID for the selected engine (defaults: id_male_epic / andrew_warm / brahma_gravelly).",
    )
    parser.add_argument("--blend", default="", help="[openvoice_lib] Blend 2+ personas, e.g. brahma_gravelly:0.6+darma_hangat:0.4")
    parser.add_argument("--ref-audio", default="", help="[openvoice_clone] Path to 5-15s clean reference voice (.wav/.mp3).")
    parser.add_argument("--base-voice", default="", help="[openvoice_clone/openvoice_lib] Base edge-tts voice for pronunciation.")
    parser.add_argument("--tau", type=float, default=None, help="[openvoice_*] Tone conversion strength (0.2-0.5).")
    parser.add_argument("--rate", default="", help="[studio_vo/openvoice_lib] Override speech rate (e.g. -5%%, +2%%).")
    parser.add_argument("--pitch", default="", help="[studio_vo/openvoice_lib] Override speech pitch (e.g. -2Hz, +0Hz).")
    parser.add_argument("--no-master", action="store_true", help="[studio_vo] Disable FFmpeg broadcast EQ/compressor.")
    parser.add_argument("--device", default="", choices=["", "cuda", "cpu"], help="[openvoice_*] Force cuda or cpu.")
    parser.add_argument("--openvoice-dir", default="", help="Override path to yaxstudio-openvoice runtime directory.")
    parser.add_argument("--no-sync", action="store_true", help="Do not auto-expand shot durations to fit VO.")
    parser.add_argument("--list-presets", action="store_true", help="List available voice presets and exit.")
    args = parser.parse_args()

    if args.list_presets:
        print_presets(args.engine)
        return

    engine = resolve_engine(args)
    if engine in ("studio_vo", "openvoice_lib", "openvoice_clone"):
        rc = run_openvoice_delegate(engine, args)
        if rc != 0:
            sys.exit(rc)
        return

    # Standard edge_tts engine — auto-fallback to OpenVoice .venv if edge_tts is not installed globally
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        runtime_dir = resolve_openvoice_dir(args.openvoice_dir)
        venv_py = resolve_openvoice_python(runtime_dir)
        if venv_py.exists() and venv_py.resolve() != Path(sys.executable).resolve():
            print(f"[VO:edge_tts] 'edge_tts' not in {sys.executable}; re-launching via {venv_py}")
            rc = subprocess.run([str(venv_py), str(Path(__file__).resolve()), *sys.argv[1:]]).returncode
            sys.exit(rc)
        print("[ERROR] 'edge-tts' is not installed. Run: python -m pip install edge-tts", file=sys.stderr)
        sys.exit(1)

    voice = args.voice or "id_male_epic"
    asyncio.run(generate_all_vo(
        Path(args.storyboard),
        Path(args.assets),
        voice,
        sync_duration=not args.no_sync,
    ))


if __name__ == "__main__":
    main()
