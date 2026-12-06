#!/usr/bin/env python3
"""
YaxStudio - Social Copywriter & SEO Persona Auto-Selector
Automatically maps a storyboard's narrative persona (or explicit override) to its
paired Social Copywriter Persona from config/social_personas.json, incorporates
optional live trend keywords, and can scaffold an Anti-Slop output/social_pack.md brief.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOCIAL_CONFIG_PATH = ROOT / "config" / "social_personas.json"
SCRIPTS_DIR = Path(__file__).resolve().parent

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from select_narrative_persona import resolve_from_storyboard  # noqa: E402


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def load_social_config(config_path: Path = SOCIAL_CONFIG_PATH) -> dict:
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_trend_keywords(raw: str) -> list[str]:
    if not raw or not raw.strip():
        return []
    parts = [p.strip() for p in raw.replace(";", ",").split(",")]
    seen: set[str] = set()
    cleaned: list[str] = []
    for p in parts:
        key = p.lower()
        if p and key not in seen:
            seen.add(key)
            cleaned.append(p)
    return cleaned


def _to_hashtag(term: str) -> str:
    clean = term.strip().lstrip("#")
    words = [w for w in clean.replace("-", " ").replace("_", " ").split() if w]
    if not words:
        return ""
    camel = "".join(w[:1].upper() + w[1:] for w in words)
    camel = "".join(ch for ch in camel if ch.isalnum())
    return f"#{camel}" if camel else ""


def suggest_hashtags(
    social_spec: dict,
    trend_keywords: list[str],
    series_hashtag: str,
    banned_hashtags: list[str],
) -> list[str]:
    banned = {b.lower() for b in banned_hashtags}
    blueprints = social_spec.get("hashtag_blueprints", {})
    tags: list[str] = []
    seen: set[str] = set()

    def _add(tag: str) -> None:
        if not tag:
            return
        low = tag.lower()
        if low in banned or low in seen or low == series_hashtag.lower():
            return
        seen.add(low)
        tags.append(tag)

    # Slot #1: Category tag
    cat_list = blueprints.get("slot_1_category", [])
    if cat_list:
        _add(cat_list[0])

    # Slot #2-#4: Blend live trend keywords first, then niche examples up to 4 tags total before series tag
    for kw in trend_keywords[:3]:
        if len(tags) >= 4:
            break
        _add(_to_hashtag(kw))

    for ex in blueprints.get("slot_2_to_4_examples", []):
        if len(tags) >= 4:
            break
        _add(ex)

    # Slot #5: Always append series hashtag
    tags = tags[:4]
    tags.append(series_hashtag)
    return tags


def select_social_persona(
    narrative_persona: str = "",
    explicit_social_persona: str = "auto",
    storyboard: dict | None = None,
    trend_keywords: list[str] | None = None,
    config_path: Path = SOCIAL_CONFIG_PATH,
) -> dict:
    cfg = load_social_config(config_path)
    personas: dict = cfg["personas"]
    mapping: dict = cfg["narrative_to_social_map"]
    brand: dict = cfg.get("brand_defaults", {})
    seo_rules: dict = cfg.get("social_seo_rules", {})
    anti_slop: dict = cfg.get("anti_slop_social_rules", {})
    trend_rules: dict = cfg.get("trend_hashtag_rules", {})

    resolved_narrative = (narrative_persona or "").strip().lower()
    narrative_source = "passed"
    project_title = ""
    story_idea = ""
    platform_ratio = ""
    total_duration = 0.0

    if storyboard:
        project_title = str(storyboard.get("project_title", "")).strip()
        story_idea = str(storyboard.get("story_idea", "") or storyboard.get("synopsis", "")).strip()
        platform_ratio = str(storyboard.get("platform", "") or storyboard.get("aspect_ratio", "")).strip()
        shots = storyboard.get("shots", [])
        total_duration = sum(float(s.get("duration_sec", 0) or 0) for s in shots)
        if not resolved_narrative or resolved_narrative == "auto":
            nr = resolve_from_storyboard(storyboard)
            resolved_narrative = nr["persona_id"]
            narrative_source = f"storyboard:{nr['source']}"

    exp = (explicit_social_persona or "auto").strip().lower()
    if exp and exp != "auto" and exp in personas:
        social_id = exp
        source = "explicit"
        reason = f"Dipilih secara eksplisit: {exp}"
    elif resolved_narrative in mapping:
        social_id = mapping[resolved_narrative]
        source = "auto_sync"
        reason = f"Auto-sync dengan narrative_persona '{resolved_narrative}' ({narrative_source})"
    else:
        social_id = "teman_begadang_empatik"
        source = "fallback"
        reason = "Default fallback (narrative_persona belum ditentukan)"

    spec = personas[social_id]
    t_kws = trend_keywords or []
    series_tag = brand.get("series_hashtag", "#KalamanaBercerita")
    suggested_tags = suggest_hashtags(
        spec,
        t_kws,
        series_tag,
        anti_slop.get("banned_hashtags", []),
    )

    is_vertical_short = ("9_16" in platform_ratio or "9:16" in platform_ratio or not platform_ratio) and (
        total_duration == 0.0 or total_duration <= 60.0
    )

    return {
        "social_persona_id": social_id,
        "source": source,
        "reason": reason,
        "paired_narrative_persona": resolved_narrative or spec.get("paired_narrative_persona", ""),
        "project_title": project_title,
        "story_idea": story_idea,
        "trend_keywords": t_kws,
        "suggested_hashtags": suggested_tags,
        "is_youtube_shorts_candidate": is_vertical_short,
        "brand_defaults": brand,
        "persona": spec,
        "social_seo_rules": seo_rules,
        "trend_hashtag_rules": trend_rules,
        "anti_slop_social_rules": anti_slop,
    }


def build_social_pack_template(result: dict) -> str:
    p = result["persona"]
    brand = result["brand_defaults"]
    tags_line = " ".join(result["suggested_hashtags"])
    title = result["project_title"] or "<Judul Episode>"
    trend_note = ", ".join(result["trend_keywords"]) if result["trend_keywords"] else "(none — evergreen mode)"
    yt_suffix = " #shorts" if result["is_youtube_shorts_candidate"] else ""

    lines = [
        f"# Social Launch Pack — {title}",
        "",
        "## Persona & SEO Brief",
        f"- **Social Persona:** `{result['social_persona_id']}` — {p['label']}",
        f"- **Narrative Persona:** `{result['paired_narrative_persona']}` ({result['reason']})",
        f"- **Voice & Tone:** {p['voice_identity']} | Tone: {p['tone']}",
        f"- **Emoji Policy:** {p['emoji_policy']}",
        f"- **Trend Keywords (Phase 1.5):** {trend_note}",
        f"- **3-Way Keyword Match:** Pastikan kata kunci utama sinkron di VO, teks Thumbnail, dan 110 karakter pertama caption.",
        "",
        "---",
        "",
        f"## 1. TikTok ({brand.get('tiktok_handle', '@kalamana.us')})",
        "### Caption",
        f"[Tulis 1-2 baris hook <=110 karakter dengan keyword utama — gaya: {p['label']}]",
        "",
        f"[Pertanyaan pemicu komentar natural — contoh pola: {p['comment_trigger_patterns'][0]}]",
        "",
        tags_line,
        "",
        "### Pinned Comment",
        f"[{p['pinned_comment_style']}]",
        "",
        "---",
        "",
        f"## 2. Instagram Reels ({brand.get('instagram_handle', '@kalamana.us')})",
        "### Caption",
        "[Tulis searchable hook <=110 karakter dengan keyword utama]",
        "",
        "\"[Kutipan inti paling tajam dari naskah VO — jangan spoiler ending]\"",
        "",
        f"[CTA natural: {p['cta_focus']}]",
        "",
        tags_line,
        "",
        "### Alt Text",
        "[Deskripsi visual adegan hero + kata kunci pencarian utama secara natural]",
        "",
        "### Pinned Comment",
        f"[{p['pinned_comment_style']}]",
        "",
        "---",
        "",
        f"## 3. YouTube ({brand.get('youtube_handle', '@kalamana.bercerita')})",
        "### Title (<= 70 chars)",
        f"[Judul SEO tajam <=70 karakter]{yt_suffix}",
        "",
        "### Description",
        "[Paragraf 1: 2 kalimat hook searchable dengan kata kunci utama — tanpa spoiler akhir cerita]",
        "",
        "[Paragraf 2: Konteks singkat episode + ajakan diskusi natural]",
        "",
        tags_line,
        "",
    ]
    return "\n".join(lines)


def print_personas(config_path: Path = SOCIAL_CONFIG_PATH) -> None:
    cfg = load_social_config(config_path)
    print("=== YaxStudio Social Copywriter & SEO Personas ===")
    for idx, (pid, spec) in enumerate(cfg["personas"].items(), start=1):
        print(f"  {idx}. {pid:<28} | {spec['label']}")
        print(f"     Paired Story : {spec['paired_narrative_persona']}")
        print(f"     Tone         : {spec['tone']}")
        print(f"     CTA Focus    : {spec['cta_focus']}")


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(
        description="Auto-select the paired YaxStudio Social Copywriter & SEO Persona and optional social_pack.md template."
    )
    ap.add_argument("--storyboard", default="", help="Path to storyboard.json to auto-resolve narrative and social personas.")
    ap.add_argument("--narrative-persona", default="", help="Narrative persona ID (e.g. kalamana_diary_intim).")
    ap.add_argument("--persona", default="auto", help="Explicit social persona ID or 'auto' for auto-sync.")
    ap.add_argument("--trend-keywords", default="", help="Comma-separated trend keywords from Phase 1.5 Trend Radar.")
    ap.add_argument("--out", default="", help="Optional output path to write a scaffolded social_pack.md template.")
    ap.add_argument("--list", action="store_true", help="List all available social copywriter personas and exit.")
    ap.add_argument("--json", action="store_true", help="Output result as formatted JSON.")
    args = ap.parse_args()

    if args.list:
        print_personas()
        return 0

    story = None
    if args.storyboard:
        sb_path = Path(args.storyboard)
        if not sb_path.exists():
            print(f"[ERROR] Storyboard not found: {sb_path}", file=sys.stderr)
            return 2
        story = json.loads(sb_path.read_text(encoding="utf-8"))

    trend_kws = parse_trend_keywords(args.trend_keywords)
    result = select_social_persona(
        narrative_persona=args.narrative_persona,
        explicit_social_persona=args.persona,
        storyboard=story,
        trend_keywords=trend_kws,
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(build_social_pack_template(result), encoding="utf-8")

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    p = result["persona"]
    print(f"[SELECTED SOCIAL PERSONA] {result['social_persona_id']} — {p['label']}")
    print(f"  Source          : {result['source']} ({result['reason']})")
    print(f"  Voice           : {p['voice_identity']}")
    print(f"  Tone            : {p['tone']}")
    print(f"  Emoji Policy    : {p['emoji_policy']}")
    print(f"  CTA Focus       : {p['cta_focus']}")
    print(f"  Pinned Comment  : {p['pinned_comment_style']}")
    print(f"  Suggested Tags  : {' '.join(result['suggested_hashtags'])}")
    if result["trend_keywords"]:
        print(f"  Trend Keywords  : {', '.join(result['trend_keywords'])}")
    print("  Hook Formulas (<=110 chars):")
    for hf in p.get("hook_formulas_110_chars", []):
        print(f"    - {hf}")
    if args.out:
        print(f"  Template Saved  : {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
