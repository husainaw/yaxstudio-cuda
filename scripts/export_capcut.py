#!/usr/bin/env python3
"""
YaxStudio - CapCut Desktop Draft Exporter
Generates a CapCut-compatible draft folder (draft_content.json & draft_meta_info.json)
containing timed visual tracks (.mp4/.png/.jpg/.jpeg/.webp), VO audio tracks, optional BGM,
and subtitle segments ready to open in CapCut Desktop.
"""

import argparse
import json
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
US = 1_000_000  # CapCut uses microseconds
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
AUDIO_EXTS = (".mp3", ".wav", ".m4a")


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def probe_duration_sec(path: Path, fallback: float) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return max(0.1, float(out))
    except Exception:
        return fallback


def find_media_asset(assets_dir: Path, sid: str) -> tuple[Path, str]:
    clip_path = assets_dir / "clips" / f"{sid}.mp4"
    if clip_path.exists():
        return clip_path, "video"
    for ext in IMAGE_EXTS:
        img_path = assets_dir / "images" / f"{sid}{ext}"
        if img_path.exists():
            return img_path, "photo"
    return assets_dir / "images" / f"{sid}.png", "photo"


def find_audio_asset(assets_dir: Path, sid: str) -> Path | None:
    for ext in AUDIO_EXTS:
        cand = assets_dir / "audio" / f"{sid}{ext}"
        if cand.exists():
            return cand
    return None


def export_capcut_draft(storyboard_path: Path, assets_dir: Path, draft_dir: Path) -> Path:
    presets = load_json(ROOT / "config" / "presets.json")
    story = load_json(storyboard_path)
    plat = presets["platforms"][story.get("platform", "youtube_16_9")]

    draft_dir.mkdir(parents=True, exist_ok=True)
    draft_id = str(uuid.uuid4()).upper()
    now_us = int(time.time() * US)

    videos_mat = []
    audios_mat = []
    texts_mat = []
    video_segments = []
    vo_segments = []
    bgm_segments = []
    text_segments = []

    cursor_us = 0
    for shot in story["shots"]:
        sid = shot["id"]
        dur_sec = float(shot["duration"])
        dur_us = int(dur_sec * US)
        mat_id = str(uuid.uuid4()).upper()
        txt_id = str(uuid.uuid4()).upper()

        media_path, media_type = find_media_asset(assets_dir, sid)

        videos_mat.append({
            "id": mat_id,
            "type": media_type,
            "path": str(media_path.resolve()),
            "duration": dur_us,
            "width": plat["width"],
            "height": plat["height"],
            "material_name": media_path.name,
        })

        video_segments.append({
            "id": str(uuid.uuid4()).upper(),
            "material_id": mat_id,
            "target_timerange": {"start": cursor_us, "duration": dur_us},
            "source_timerange": {"start": 0, "duration": dur_us},
            "speed": 1.0,
            "volume": 0.0 if media_type == "video" else 1.0,
        })

        vo_path = find_audio_asset(assets_dir, sid)
        if vo_path is not None:
            vo_id = str(uuid.uuid4()).upper()
            vo_dur_sec = min(dur_sec, probe_duration_sec(vo_path, dur_sec))
            vo_dur_us = int(vo_dur_sec * US)
            audios_mat.append({
                "id": vo_id,
                "type": "extract_music",
                "path": str(vo_path.resolve()),
                "duration": vo_dur_us,
                "name": vo_path.name,
            })
            vo_segments.append({
                "id": str(uuid.uuid4()).upper(),
                "material_id": vo_id,
                "target_timerange": {"start": cursor_us + int(0.2 * US), "duration": vo_dur_us},
                "source_timerange": {"start": 0, "duration": vo_dur_us},
                "speed": 1.0,
                "volume": 1.0,
            })

        vo_text = shot.get("vo_text", "").strip()
        if vo_text:
            texts_mat.append({
                "id": txt_id,
                "type": "subtitle",
                "content": json.dumps({"text": vo_text}, ensure_ascii=False),
            })
            text_segments.append({
                "id": str(uuid.uuid4()).upper(),
                "material_id": txt_id,
                "target_timerange": {
                    "start": cursor_us + int(0.3 * US),
                    "duration": max(US, dur_us - int(0.6 * US)),
                },
            })

        cursor_us += dur_us

    # Optional BGM track
    bgm_str = str(story.get("audio", {}).get("bgm_path", "")).strip()
    if bgm_str:
        bgm_path = Path(bgm_str)
        if not bgm_path.is_absolute():
            cand = storyboard_path.parent / bgm_path
            if cand.exists():
                bgm_path = cand
        if bgm_path.exists() and cursor_us > 0:
            bgm_id = str(uuid.uuid4()).upper()
            bgm_src_us = int(probe_duration_sec(bgm_path, cursor_us / US) * US)
            bgm_play_us = min(cursor_us, bgm_src_us)
            audios_mat.append({
                "id": bgm_id,
                "type": "music",
                "path": str(bgm_path.resolve()),
                "duration": bgm_src_us,
                "name": bgm_path.name,
            })
            bgm_segments.append({
                "id": str(uuid.uuid4()).upper(),
                "material_id": bgm_id,
                "target_timerange": {"start": 0, "duration": bgm_play_us},
                "source_timerange": {"start": 0, "duration": bgm_play_us},
                "speed": 1.0,
                "volume": 0.25,
            })

    tracks = [
        {"id": str(uuid.uuid4()).upper(), "type": "video", "segments": video_segments},
        {"id": str(uuid.uuid4()).upper(), "type": "text", "segments": text_segments},
    ]
    if vo_segments:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "audio", "segments": vo_segments})
    if bgm_segments:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "audio", "segments": bgm_segments})

    draft_content = {
        "id": draft_id,
        "version": 360000,
        "canvas_config": {"width": plat["width"], "height": plat["height"], "ratio": "original"},
        "fps": plat["fps"],
        "duration": cursor_us,
        "materials": {
            "videos": videos_mat,
            "audios": audios_mat,
            "texts": texts_mat,
        },
        "tracks": tracks,
    }

    draft_meta = {
        "draft_id": draft_id,
        "draft_name": story["project_title"],
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "draft_fold_path": str(draft_dir.resolve()),
        "draft_root_path": str(draft_dir.parent.resolve()),
    }

    (draft_dir / "draft_content.json").write_text(json.dumps(draft_content, indent=2, ensure_ascii=False), encoding="utf-8")
    (draft_dir / "draft_meta_info.json").write_text(json.dumps(draft_meta, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[OK] CapCut Draft exported to: {draft_dir} "
        f"({len(video_segments)} visual, {len(vo_segments)} VO, {len(bgm_segments)} BGM, {len(text_segments)} subtitle)"
    )
    print("     Salin folder ini ke direktori CapCut Drafts Anda (umumnya: %LOCALAPPDATA%\\CapCut\\User Data\\Projects\\com.lveditor.draft\\)")
    return draft_dir


def main():
    parser = argparse.ArgumentParser(description="Export storyboard to CapCut Desktop Draft.")
    parser.add_argument("--storyboard", default=str(ROOT / "project" / "storyboard.json"))
    parser.add_argument("--assets", default=str(ROOT / "assets"))
    parser.add_argument("--out", default=str(ROOT / "output" / "capcut_draft"))
    args = parser.parse_args()
    export_capcut_draft(Path(args.storyboard), Path(args.assets), Path(args.out))


if __name__ == "__main__":
    main()
