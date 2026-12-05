#!/usr/bin/env python3
"""
YaxStudio - Remotion Project Sync
Syncs storyboard.json, config/presets.json, config/visual_styles.json, and assets/ into
remotion-engine/public/project_data/ and remotion-engine/src/manifest.json so Remotion Studio
and CLI can preview and render with style-aware overlays.
"""

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "remotion-engine" / "public" / "project_data"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
AUDIO_EXTS = (".mp3", ".wav", ".m4a")

# Style-specific visual defaults for Remotion overlays
STYLE_FX_DEFAULTS = {
    "shuimo_ink_wash": {"enable_ink_particles": True, "vignette_opacity": 0.58},
    "dark_cinematic_documentary": {"enable_ink_particles": False, "vignette_opacity": 0.55},
    "3d_visual_explainer": {"enable_ink_particles": False, "vignette_opacity": 0.22},
    "anime_metaphor": {"enable_ink_particles": True, "vignette_opacity": 0.38},
    "minimalist_sketch_explainer": {"enable_ink_particles": False, "vignette_opacity": 0.14},
    "whimsical_crayon_storybook": {"enable_ink_particles": False, "vignette_opacity": 0.08},
    "cobalt_riso_editorial": {"enable_ink_particles": False, "vignette_opacity": 0.06},
    "kawaii_ink_doodle": {"enable_ink_particles": False, "vignette_opacity": 0.0},
    "pastel_papercraft_diorama": {"enable_ink_particles": False, "vignette_opacity": 0.14},
    "custom": {"enable_ink_particles": False, "vignette_opacity": 0.35},
}


def resolve_style_fx(story: dict) -> dict:
    style_key = story.get("visual_style") or "shuimo_ink_wash"
    styles_path = ROOT / "config" / "visual_styles.json"
    paper_overlay = style_key in ("shuimo_ink_wash", "minimalist_sketch_explainer")
    if styles_path.exists():
        styles = json.loads(styles_path.read_text(encoding="utf-8"))
        spec = styles.get(style_key) or styles.get("shuimo_ink_wash") or {}
        paper_overlay = bool(spec.get("paper_overlay", paper_overlay))
    fx = STYLE_FX_DEFAULTS.get(style_key, STYLE_FX_DEFAULTS["custom"])
    return {
        "visual_style": style_key,
        "paper_overlay": paper_overlay,
        "enable_ink_particles": fx["enable_ink_particles"],
        "vignette_opacity": fx["vignette_opacity"],
    }


def sync_remotion(
    storyboard_path: Path,
    assets_dir: Path,
    subtitle_style: str = "outline",
    remotion_dir: Path | None = None,
) -> Path:
    presets = json.loads((ROOT / "config" / "presets.json").read_text(encoding="utf-8"))
    story = json.loads(storyboard_path.read_text(encoding="utf-8"))
    plat = presets["platforms"][story.get("platform", "reels_tiktok_9_16")]
    style_fx = resolve_style_fx(story)

    target_remotion = remotion_dir if remotion_dir is not None else (ROOT / "remotion-engine")
    pub_dir = target_remotion / "public" / "project_data"
    pub_dir.mkdir(parents=True, exist_ok=True)
    media_dir = pub_dir / "media"
    if media_dir.exists():
        shutil.rmtree(media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)

    shots_manifest = []
    for shot in story["shots"]:
        sid = shot["id"]
        media_rel = None
        media_type = "image"

        clip_src = assets_dir / "clips" / f"{sid}.mp4"
        if clip_src.exists():
            dst = media_dir / f"{sid}.mp4"
            shutil.copy2(clip_src, dst)
            media_rel = f"project_data/media/{sid}.mp4"
            media_type = "video"
        else:
            for ext in IMAGE_EXTS:
                img_cand = assets_dir / "images" / f"{sid}{ext}"
                if img_cand.exists():
                    dst = media_dir / f"{sid}{ext}"
                    shutil.copy2(img_cand, dst)
                    media_rel = f"project_data/media/{sid}{ext}"
                    break

        audio_rel = None
        for ext in AUDIO_EXTS:
            cand = assets_dir / "audio" / f"{sid}{ext}"
            if cand.exists():
                dst_a = media_dir / f"{sid}{ext}"
                shutil.copy2(cand, dst_a)
                audio_rel = f"project_data/media/{sid}{ext}"
                break

        shots_manifest.append({
            "id": sid,
            "duration": float(shot["duration"]),
            "camera": shot.get("camera", "slow_dolly_in"),
            "accent_color": shot.get("accent_color", "warm gold"),
            "vo_text": shot.get("vo_text", ""),
            "media_src": media_rel,
            "media_type": media_type,
            "audio_src": audio_rel,
        })

    bgm_rel = None
    bgm_str = str(story.get("audio", {}).get("bgm_path", "")).strip()
    if bgm_str:
        bgm_src = Path(bgm_str)
        if not bgm_src.is_absolute():
            rel_cand = storyboard_path.parent / bgm_src
            if rel_cand.exists():
                bgm_src = rel_cand
        if bgm_src.exists():
            shutil.copy2(bgm_src, media_dir / bgm_src.name)
            bgm_rel = f"project_data/media/{bgm_src.name}"

    manifest = {
        "project_title": story.get("project_title", "YaxStudio Video"),
        "episode_label": story.get("episode_label", "Episode 1"),
        "visual_style": style_fx["visual_style"],
        "paper_overlay": style_fx["paper_overlay"],
        "enable_ink_particles": style_fx["enable_ink_particles"],
        "vignette_opacity": style_fx["vignette_opacity"],
        "width": plat["width"],
        "height": plat["height"],
        "fps": plat["fps"],
        "subtitle_style": subtitle_style,
        "subtitle_margin_v": plat["subtitle_margin_v"],
        "subtitle_font_size": plat["subtitle_font_size"],
        "title_duration": 2.2,
        "bgm_src": bgm_rel,
        "shots": shots_manifest,
    }

    out_json = target_remotion / "src" / "manifest.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"[SYNC] Remotion manifest written: {out_json} "
        f"({len(shots_manifest)} shots, {plat['width']}x{plat['height']}@{plat['fps']}fps, "
        f"style={style_fx['visual_style']}, particles={style_fx['enable_ink_particles']})"
    )
    return out_json


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync storyboard and assets into Remotion engine.")
    parser.add_argument("--storyboard", default=str(ROOT / "project" / "storyboard.json"))
    parser.add_argument("--assets", default=str(ROOT / "assets"))
    parser.add_argument("--subtitle-style", default="outline", choices=["outline", "box", "none"])
    parser.add_argument("--remotion-dir", default=str(ROOT / "remotion-engine"), help="Target remotion-engine directory.")
    args = parser.parse_args()
    sync_remotion(
        Path(args.storyboard),
        Path(args.assets),
        subtitle_style=args.subtitle_style,
        remotion_dir=Path(args.remotion_dir),
    )


if __name__ == "__main__":
    main()
