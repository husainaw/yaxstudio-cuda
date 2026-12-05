#!/usr/bin/env python3
"""
Shuimo 2.5D Studio - Prompt & Production Pack Generator
Generates Google Flow (Imagen/Veo), GPT Image, Voice-Over, and SFX/BGM cue sheets
from storyboard.json + persona.json + presets.json.
"""

import argparse
import json
from pathlib import Path

from select_narrative_persona import resolve_from_storyboard

ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve_visual_style(story: dict) -> dict:
    styles_path = ROOT / "config" / "visual_styles.json"
    if styles_path.exists():
        styles = load_json(styles_path)
        key = story.get("visual_style") or "shuimo_ink_wash"
        spec = dict(styles.get(key) or styles["shuimo_ink_wash"])
        if key == "custom" and str(story.get("custom_visual_style", "")).strip():
            custom_desc = str(story["custom_visual_style"]).strip()
            spec["art_style"] = custom_desc
            spec["motion_dna"] = (
                f"Smooth 2.5D cinematic motion preserving the visual style ({custom_desc}); "
                f"smooth easing, zero handheld shake, subtle atmospheric movement"
            )
        spec["key"] = key
        return spec
    persona = load_json(ROOT / "config" / "persona.json")
    vdna = persona["visual_dna"]
    return {
        "key": "shuimo_ink_wash",
        "label": "Modern Shuimo Ink-Wash",
        "art_style": vdna["art_style"],
        "technique": f"{vdna['brushwork']}, {vdna['canvas_texture']}",
        "color_rule": "monochrome charcoal ink and warm aged sepia parchment base with a single emotional accent of {accent}",
        "lighting": vdna["lighting"],
        "motion_dna": "2.5D ink-wash motion painting animation, preserve hand-painted Xuan paper grain and ink brushwork throughout motion, smooth cinematic easing, zero handheld shake",
        "negatives": ", ".join(persona["negative_constraints"]),
    }


def build_prompt_pack(storyboard_path: Path, output_dir: Path) -> Path:
    persona = load_json(ROOT / "config" / "persona.json")
    presets = load_json(ROOT / "config" / "presets.json")
    story = load_json(storyboard_path)
    style_spec = resolve_visual_style(story)
    narrative_res = resolve_from_storyboard(story)
    nar_persona = narrative_res["persona"]
    nar_id = narrative_res["persona_id"]
    nar_pause = float(nar_persona.get("pause_sec", 0.7))

    theme_key = story.get("theme", "wuxia_xianxia")
    platform_key = story.get("platform", "youtube_16_9")

    theme = presets["themes"].get(theme_key)
    platform = presets["platforms"].get(platform_key)
    if not theme:
        raise ValueError(f"Unknown theme '{theme_key}'. Available: {list(presets['themes'].keys())}")
    if not platform:
        raise ValueError(f"Unknown platform '{platform_key}'. Available: {list(presets['platforms'].keys())}")

    negatives = style_spec["negatives"]
    char_sheet = story.get("character_sheet", {})
    char_block = " | ".join(f"{k}: {v}" for k, v in char_sheet.items())
    voice_direction = nar_persona.get("voice_direction") or persona["audio_direction"]["voice_over"]

    output_dir.mkdir(parents=True, exist_ok=True)
    md_lines = [
        f"# Production Prompt Pack — {story['project_title']}",
        "",
        f"- **Visual Style:** `{style_spec['key']}` ({style_spec['label']})",
        f"- **Narrative Persona:** `{nar_id}` ({nar_persona['label']} — _{narrative_res['source']}, conf {narrative_res['confidence']}_)",
        f"- **POV & Tone:** {nar_persona['pov']} | {nar_persona['tone']}",
        f"- **Theme:** `{theme_key}` ({theme['label']})",
        f"- **Platform:** `{platform_key}` ({platform['label']} — {platform['width']}x{platform['height']} @ {platform['fps']}fps)",
        f"- **Voice Direction:** {voice_direction}",
        f"- **BGM Direction:** {theme['music_style']}",
        f"- **Character Lock:** {char_block}",
        "",
        "---",
        "",
    ]

    vo_lines = [
        f"# Voice-Over Script — {story['project_title']}",
        f"# Narrative Persona: {nar_id} ({nar_persona['label']})",
        f"# POV & Tone: {nar_persona['pov']} | {nar_persona['tone']}",
        f"# Voice Direction: {voice_direction}",
        "",
    ]

    structured_out = {
        "project_title": story["project_title"],
        "visual_style": style_spec["key"],
        "narrative_persona": nar_id,
        "narrative_persona_label": nar_persona["label"],
        "narrative_persona_source": narrative_res["source"],
        "narrative_voice_direction": voice_direction,
        "theme": theme_key,
        "platform": platform_key,
        "bgm_prompt": f"{theme['music_style']}, slow epic build-up, cinematic storytelling soundtrack, no vocals",
        "shots": [],
    }

    for idx, shot in enumerate(story["shots"], start=1):
        accent = shot.get("accent_color") or theme["default_accents"][(idx - 1) % len(theme["default_accents"])]
        color_line = style_spec["color_rule"].format(accent=accent)
        world_keywords = str(story.get("world_setting", "")).strip() or theme["world_keywords"]

        image_prompt = (
            f"{style_spec['art_style']}. "
            f"World setting: {world_keywords}. "
            f"Composition: {shot['composition']}. "
            f"Characters: {char_block}. "
            f"Technique: {style_spec['technique']}. "
            f"Color palette: {color_line}. "
            f"Lighting: {style_spec['lighting']}. "
            f"Format: {platform['aspect_ratio_prompt']}. "
            f"Avoid: {negatives}."
        )

        flow_motion_prompt = (
            f"{shot['camera'].replace('_', ' ')}, {shot['motion_note']}. "
            f"{style_spec['motion_dna']}."
        )

        md_lines.extend([
            f"## {shot['id']} ({shot['duration']}s | Camera: `{shot['camera']}` | Accent: `{accent}`)",
            "",
            "### 1. Image Prompt (Google Flow Imagen / GPT Image)",
            "```text",
            image_prompt,
            "```",
            "",
            "### 2. Image-to-Video Motion Prompt (Google Flow Veo / Kling — Opsional)",
            "```text",
            flow_motion_prompt,
            "```",
            "",
            f"### 3. Voice-Over & Audio",
            f"- **VO Text:** \"{shot['vo_text']}\"",
            f"- **SFX Cue:** {shot.get('sfx', 'subtle wind and ink-brush whoosh')}",
            f"- **Save Asset As:** `assets/images/{shot['id']}.png` (atau `assets/clips/{shot['id']}.mp4`) dan `assets/audio/{shot['id']}.mp3`",
            "",
            "---",
            "",
        ])

        vo_lines.append(f"[{shot['id']} | {shot['duration']}s]")
        vo_lines.append(shot["vo_text"])
        vo_lines.append(f"[pause {nar_pause:.2f}s]")
        vo_lines.append("")

        structured_out["shots"].append({
            "id": shot["id"],
            "duration": shot["duration"],
            "image_prompt": image_prompt,
            "motion_prompt": flow_motion_prompt,
            "vo_text": shot["vo_text"],
            "sfx": shot.get("sfx", ""),
        })

    prompt_md = output_dir / "prompts_pack.md"
    vo_txt = output_dir / "voiceover_script.txt"
    pack_json = output_dir / "prompts_pack.json"

    prompt_md.write_text("\n".join(md_lines), encoding="utf-8")
    vo_txt.write_text("\n".join(vo_lines), encoding="utf-8")
    pack_json.write_text(json.dumps(structured_out, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[OK] Prompt pack written to: {prompt_md}")
    print(f"[OK] VO script written to:   {vo_txt}")
    print(f"[OK] JSON pack written to:   {pack_json}")
    return prompt_md


def main():
    parser = argparse.ArgumentParser(description="Generate Shuimo 2.5D prompt packs.")
    parser.add_argument("--storyboard", default=str(ROOT / "project" / "storyboard.json"))
    parser.add_argument("--out", default=str(ROOT / "output" / "prompts"))
    args = parser.parse_args()
    build_prompt_pack(Path(args.storyboard), Path(args.out))


if __name__ == "__main__":
    main()
