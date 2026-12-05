#!/usr/bin/env python3
"""
YaxStudio - Narrative / Scriptwriter Persona Auto-Selector
Automatically chooses the best-fitting scriptwriter persona from story idea,
theme, and visual style, and returns a concise storytelling brief + recommended VO.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "narrative_personas.json"

SPECIFIC_THEMES = {"nusantara_epik", "wuxia_xianxia", "dark_samurai", "mythic_fantasy"}

# Extra structural/intent heuristics beyond plain keyword lists
EXPLAINER_OPENERS = re.compile(
    r"\b(kenapa|mengapa|bagaimana|apa jadinya|cara kerja|fakta ilmiah|what if|how does|why do|why does)\b",
    re.IGNORECASE,
)
FIRST_PERSON_SIGNAL = re.compile(r"\b(aku|akuku|diriku|gue|gua|curhat|diary)\b", re.IGNORECASE)
DATA_YEAR_SIGNAL = re.compile(r"\b(1[89]\d{2}|20[0-2]\d|\d+\s*(miliar|triliun|juta|billion|million))\b", re.IGNORECASE)


def load_narrative_config(config_path: Path = CONFIG_PATH) -> dict:
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _match_keyword(text_lower: str, kw: str) -> bool:
    kw_l = kw.strip().lower()
    if not kw_l:
        return False
    pattern = r"(?<!\w)" + re.escape(kw_l) + r"(?!\w)"
    return re.search(pattern, text_lower) is not None


def select_micro_arc(craft: dict, num_shots: int) -> list[str]:
    arcs = craft.get("micro_arcs", {})
    if num_shots <= 3:
        return arcs.get("3_shots_20_30s", [])
    if num_shots <= 6:
        return arcs.get("5_shots_40_50s", [])
    if num_shots <= 10:
        return arcs.get("7_to_9_shots_60_90s", [])
    return arcs.get("12_plus_shots_longform", [])


def select_narrative_persona(
    idea: str = "",
    theme: str = "auto",
    visual_style: str = "",
    explicit_persona: str = "auto",
    num_shots: int = 5,
    config_path: Path = CONFIG_PATH,
) -> dict:
    """Resolve the best narrative/scriptwriter persona and storytelling brief."""
    cfg = load_narrative_config(config_path)
    personas: dict = cfg["personas"]
    craft: dict = cfg.get("storytelling_craft", {})

    exp = (explicit_persona or "auto").strip().lower()
    if exp and exp != "auto" and exp in personas:
        spec = personas[exp]
        return {
            "persona_id": exp,
            "source": "explicit",
            "confidence": 1.0,
            "score": None,
            "reasons": [f"Dipilih secara eksplisit: {exp}"],
            "runner_up": None,
            "persona": spec,
            "micro_arc": select_micro_arc(craft, num_shots),
            "storytelling_craft": craft,
        }

    text = (idea or "").strip()
    text_lower = text.lower()
    theme_key = (theme or "auto").strip().lower()
    style_key = (visual_style or "").strip().lower()

    scored: list[tuple[float, str, list[str]]] = []

    for pid, spec in personas.items():
        score = 0.0
        reasons: list[str] = []

        # 1. Story idea keyword & phrase matching
        matched_kws: list[str] = []
        for kw in spec.get("match_keywords", []):
            if _match_keyword(text_lower, kw):
                weight = 4.0 if " " in kw.strip() else 2.5
                score += weight
                matched_kws.append(kw)
        if matched_kws:
            preview = ", ".join(matched_kws[:5])
            reasons.append(f"Kata kunci ide cocok ({len(matched_kws)}): {preview}")

        # 2. Structural / linguistic intent signals
        if pid == "explainer_cerdas_editorial" and EXPLAINER_OPENERS.search(text_lower):
            score += 3.0
            reasons.append("Pola pertanyaan/penjelasan terdeteksi ('kenapa/bagaimana/cara kerja')")
        if pid == "kalamana_diary_intim" and FIRST_PERSON_SIGNAL.search(text_lower):
            score += 2.5
            reasons.append("Sudut pandang personal/orang pertama terdeteksi ('aku/diary/curhat')")
        if pid == "dokumenter_investigatif" and DATA_YEAR_SIGNAL.search(text_lower):
            score += 2.0
            reasons.append("Angka skala/tahun historis terdeteksi (cocok untuk cold-open dokumenter)")

        # 3. Theme affinity
        best_themes = [t.lower() for t in spec.get("best_for_themes", [])]
        if theme_key and theme_key != "auto" and theme_key in best_themes:
            if theme_key in SPECIFIC_THEMES:
                # Primary match for epic/world themes
                t_weight = 4.0 if pid == "pujangga_epik_filosofis" else 1.5
            else:
                t_weight = 1.2
            score += t_weight
            reasons.append(f"Selaras dengan tema '{theme_key}' (+{t_weight:.1f})")

        # 4. Visual style synergy
        best_styles = [s.lower() for s in spec.get("best_for_styles", [])]
        if style_key and style_key != "custom" and style_key in best_styles:
            s_weight = 3.0 if best_styles[0] == style_key else 1.8
            score += s_weight
            reasons.append(f"Sinergi gaya visual '{style_key}' (+{s_weight:.1f})")

        # Mild deterministic tie-breaker favoring Kalamana Diary Intim / Pujangga if completely blank
        if pid == "kalamana_diary_intim":
            score += 0.05
        elif pid == "pujangga_epik_filosofis":
            score += 0.04

        scored.append((score, pid, reasons))

    scored.sort(key=lambda x: x[0], reverse=True)
    top_score, top_id, top_reasons = scored[0]
    second_score, second_id, _ = scored[1]

    if top_score <= 0.1:
        top_reasons = ["Default fallback (belum ada sinyal kata kunci/tema spesifik)"]
        confidence = 0.5
    else:
        margin = max(0.0, top_score - second_score)
        confidence = round(min(0.98, 0.55 + (margin / max(top_score, 1.0)) * 0.43), 2)

    return {
        "persona_id": top_id,
        "source": "auto",
        "confidence": confidence,
        "score": round(top_score, 2),
        "reasons": top_reasons,
        "runner_up": {
            "persona_id": second_id,
            "label": personas[second_id]["label"],
            "score": round(second_score, 2),
        },
        "persona": personas[top_id],
        "micro_arc": select_micro_arc(craft, num_shots),
        "storytelling_craft": craft,
    }


def resolve_from_storyboard(storyboard: dict, config_path: Path = CONFIG_PATH) -> dict:
    """Resolve narrative persona directly from a storyboard.json dictionary."""
    shots = storyboard.get("shots", [])
    idea_parts = [
        str(storyboard.get("project_title", "")),
        str(storyboard.get("story_idea", "")),
        str(storyboard.get("synopsis", "")),
        str(storyboard.get("world_setting", "")),
    ]
    # Include brief VO sample if present so existing storyboards auto-detect accurately
    vo_sample = " ".join(str(s.get("vo_text", "")) for s in shots[:3])
    if vo_sample.strip():
        idea_parts.append(vo_sample)
    idea_blob = " ".join(p for p in idea_parts if p.strip())

    return select_narrative_persona(
        idea=idea_blob,
        theme=str(storyboard.get("theme", "auto")),
        visual_style=str(storyboard.get("visual_style", "")),
        explicit_persona=str(storyboard.get("narrative_persona", "auto")),
        num_shots=len(shots) if shots else 5,
        config_path=config_path,
    )


def print_personas(config_path: Path = CONFIG_PATH) -> None:
    cfg = load_narrative_config(config_path)
    print("=== YaxStudio Narrative / Scriptwriter Personas ===")
    for idx, (pid, spec) in enumerate(cfg["personas"].items(), start=1):
        print(f"  {idx}. {pid:<28} | {spec['label']}")
        print(f"     POV/Tone : {spec['pov']} — {spec['tone']}")
        print(f"     Styles   : {', '.join(spec.get('best_for_styles', []))}")
        vo = spec.get("recommended_vo", {})
        print(
            f"     Rec VO   : studio_vo={vo.get('studio_vo', [])[:2]}, "
            f"openvoice={vo.get('openvoice_lib', [])[:2]}, edge={vo.get('edge_tts', [])[:2]}"
        )


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Auto-select the best YaxStudio Narrative / Scriptwriter Persona from story idea, theme, and visual style."
    )
    ap.add_argument("--idea", default="", help="Story title, synopsis, or 1-3 sentence creative idea.")
    ap.add_argument("--theme", default="auto", help="World theme preset (e.g. nusantara_epik, biography_wisdom, auto).")
    ap.add_argument("--visual-style", default="", help="Visual style key (e.g. shuimo_ink_wash, kawaii_ink_doodle).")
    ap.add_argument("--persona", default="auto", help="Explicit persona ID or 'auto' for automatic selection.")
    ap.add_argument("--shots", type=int, default=5, help="Target number of shots (selects matching micro-arc).")
    ap.add_argument("--storyboard", default="", help="Optional path to storyboard.json to evaluate directly.")
    ap.add_argument("--list", action="store_true", help="List all available narrative personas and exit.")
    ap.add_argument("--json", action="store_true", help="Output result as formatted JSON.")
    args = ap.parse_args()

    if args.list:
        print_personas()
        return 0

    if args.storyboard:
        sb_path = Path(args.storyboard)
        if not sb_path.exists():
            print(f"[ERROR] Storyboard not found: {sb_path}", file=sys.stderr)
            return 2
        story = json.loads(sb_path.read_text(encoding="utf-8"))
        result = resolve_from_storyboard(story)
    else:
        result = select_narrative_persona(
            idea=args.idea,
            theme=args.theme,
            visual_style=args.visual_style,
            explicit_persona=args.persona,
            num_shots=args.shots,
        )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    p = result["persona"]
    print(f"[SELECTED PERSONA] {result['persona_id']} — {p['label']}")
    print(f"  Source     : {result['source']} (confidence={result['confidence']}, score={result['score']})")
    print(f"  Reasons    : {'; '.join(result['reasons'])}")
    if result.get("runner_up"):
        ru = result["runner_up"]
        print(f"  Runner-up  : {ru['persona_id']} (score={ru['score']})")
    print(f"  POV        : {p['pov']}")
    print(f"  Tone       : {p['tone']}")
    print(f"  Pacing     : {p['pacing']}")
    print(f"  Hook Style : {p['hook_style']}")
    print(f"  Ending     : {p['ending_style']}")
    print(f"  Voice Dir  : {p['voice_direction']}")
    print(f"  Rec VO     : {json.dumps(p.get('recommended_vo', {}), ensure_ascii=False)}")
    print(f"  Micro-Arc  : {' -> '.join(result['micro_arc'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
