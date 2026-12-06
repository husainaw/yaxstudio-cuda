#!/usr/bin/env python3
"""
YaxStudio - Deterministic Anti-Slop & Social SEO Linter
Audits storyboard.json (VO narrative craft) and social_pack.md (captions, hashtags,
YouTube titles, emoji wall, engagement bait, and 3-Way Keyword Match) using
config/narrative_personas.json and config/social_personas.json as single source of truth.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NARRATIVE_CONFIG_PATH = ROOT / "config" / "narrative_personas.json"
SOCIAL_CONFIG_PATH = ROOT / "config" / "social_personas.json"

EMOJI_PATTERN = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]",
    flags=re.UNICODE,
)

HASHTAG_PATTERN = re.compile(r"#[\w\u00C0-\u024F]+", flags=re.UNICODE)
PLACEHOLDER_PATTERN = re.compile(r"\[(?:Tulis|Pertanyaan|Kutipan|CTA|Deskripsi|Judul|Paragraf)[^\]]{3,}\]|<Judul Episode>")

CONCRETE_DETAIL_HINTS = re.compile(
    r"\b(?:\d{1,4}|jam\s+\d|pukul\s+\d|kopi|layar|ponsel|hp|cermin|struk|kamar|meja|kursi|"
    r"hujan|jendela|pintu|lampu|tinta|pedang|keris|kabut|api|air|darah|kertas|surat|jam|"
    r"subuh|malam|pagi|senja|kereta|jalan|kantor|lift|dompet|rekening|chat|notifikasi|"
    r"screen|coffee|mirror|clock|rain|window|door|desk|receipt|phone|ink|blade|sword)\b",
    re.IGNORECASE,
)


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _add_issue(
    issues: list[dict],
    severity: str,
    scope: str,
    rule_id: str,
    message: str,
    snippet: str = "",
) -> None:
    issues.append(
        {
            "severity": severity,
            "scope": scope,
            "rule_id": rule_id,
            "message": message,
            "snippet": snippet[:140],
        }
    )


def audit_storyboard(storyboard: dict, narrative_cfg: dict) -> list[dict]:
    issues: list[dict] = []
    craft = narrative_cfg.get("storytelling_craft", {})
    banlist = [p.strip() for p in craft.get("anti_cliche_banlist", []) if p.strip()]
    anti_slop = craft.get("anti_slop_rules", {})
    regex_rules = anti_slop.get("llm_ism_regex_patterns", [])
    max_words_warn = int(anti_slop.get("max_words_per_shot_warning_id", 24))

    shots = storyboard.get("shots", [])
    if not shots:
        _add_issue(issues, "ERROR", "storyboard", "empty_shots", "Storyboard tidak memiliki shot sama sekali.")
        return issues

    first_words: list[str] = []
    concrete_hits = 0

    for idx, shot in enumerate(shots, start=1):
        scope = f"shot_{idx:02d}"
        vo = str(shot.get("vo_text", "") or "").strip()
        if not vo:
            _add_issue(issues, "WARN", scope, "empty_vo", "Shot tidak memiliki teks VO.")
            continue

        vo_lower = vo.lower()
        words = [w for w in re.split(r"\s+", vo) if w]
        word_count = len(words)

        if word_count > max_words_warn:
            _add_issue(
                issues,
                "WARN",
                scope,
                "shot_too_wordy",
                f"VO terlalu padat ({word_count} kata; target nyaman 14-22 kata agar jeda napas terasa alami).",
                vo,
            )

        if words:
            first_word = re.sub(r"[^\w]+", "", words[0].lower())
            first_words.append(first_word)

        if CONCRETE_DETAIL_HINTS.search(vo):
            concrete_hits += 1

        # Exact banned cliche phrases
        for phrase in banlist:
            # Skip placeholder template string like "Bukan hanya X, tapi juga Y" (handled by regex)
            if " x," in phrase.lower() or " y" in phrase.lower():
                continue
            if phrase.lower() in vo_lower:
                _add_issue(
                    issues,
                    "ERROR",
                    scope,
                    "banned_narrative_cliche",
                    f"Frasa AI-slop / klise terdeteksi: '{phrase}'.",
                    vo,
                )

        # Regex LLM-ism rules
        for rule in regex_rules:
            rid = rule.get("id", "llm_ism")
            pat = rule.get("pattern", "")
            msg = rule.get("message", "Pola AI slop terdeteksi.")
            if not pat:
                continue
            # generic_hook_id only applies strongly to Shot 1; flat_then_chain_id applies to Shot 2+
            if rid == "generic_hook_id" and idx != 1:
                continue
            if rid == "flat_then_chain_id" and idx == 1:
                continue
            if re.search(pat, vo, flags=re.IGNORECASE):
                sev = "WARN" if rid == "flat_then_chain_id" else "ERROR"
                _add_issue(issues, sev, scope, rid, msg, vo)

    # Check 3 consecutive identical shot openers
    for i in range(len(first_words) - 2):
        if first_words[i] and first_words[i] == first_words[i + 1] == first_words[i + 2]:
            _add_issue(
                issues,
                "WARN",
                f"shot_{i + 1:02d}-shot_{i + 3:02d}",
                "repetitive_opener",
                f"3 shot berurutan diawali kata yang sama ('{first_words[i]}') — variasikan ritme pembuka.",
            )
            break

    # Concrete detail density check (for 4+ shots)
    if len(shots) >= 4 and concrete_hits == 0:
        _add_issue(
            issues,
            "WARN",
            "storyboard",
            "low_concrete_detail",
            "Belum terdeteksi detail indrawi/objek/angka konkret di naskah — tambahkan detail nyata agar tidak terasa abstrak seperti AI slop.",
        )

    return issues


def _split_social_sections(markdown_text: str) -> dict[str, str]:
    """Split social_pack.md into platform blocks (tiktok, instagram, youtube)."""
    sections: dict[str, str] = {}
    current_key = ""
    buf: list[str] = []

    def _flush() -> None:
        if current_key and buf:
            sections[current_key] = "\n".join(buf).strip()

    for line in markdown_text.splitlines():
        if re.match(r"^##\s+", line):
            _flush()
            buf = []
            low = line.lower()
            if "tiktok" in low:
                current_key = "tiktok"
            elif "instagram" in low or "reels" in low:
                current_key = "instagram"
            elif "youtube" in low:
                current_key = "youtube"
            else:
                current_key = ""
        else:
            if current_key:
                buf.append(line)
    _flush()
    return sections


def _extract_subsection(section_text: str, heading_keyword: str) -> str:
    lines = section_text.splitlines()
    capturing = False
    out: list[str] = []
    for line in lines:
        if re.match(r"^###\s+", line):
            if capturing:
                break
            if heading_keyword.lower() in line.lower():
                capturing = True
            continue
        if capturing:
            out.append(line)
    return "\n".join(out).strip()


def audit_social_pack(
    markdown_text: str,
    social_cfg: dict,
    allow_no_series_tag: bool = False,
) -> tuple[list[dict], dict[str, str]]:
    issues: list[dict] = []
    seo_rules = social_cfg.get("social_seo_rules", {})
    anti_slop = social_cfg.get("anti_slop_social_rules", {})
    brand = social_cfg.get("brand_defaults", {})

    banned_tags = {t.lower() for t in anti_slop.get("banned_hashtags", [])}
    banned_phrases = [p.strip() for p in anti_slop.get("banned_phrases", []) if p.strip()]
    regex_rules = anti_slop.get("slop_regex_patterns", [])
    series_tag = brand.get("series_hashtag", "#KalamanaBercerita")
    min_tags, max_tags = seo_rules.get("hashtag_count_range", [4, 5])
    max_emojis = int(seo_rules.get("max_emojis_per_caption", 2))
    yt_max_title = int(seo_rules.get("youtube_title_max_chars", 70))

    # Check unfilled template placeholders
    ph_match = PLACEHOLDER_PATTERN.search(markdown_text)
    if ph_match:
        _add_issue(
            issues,
            "ERROR",
            "social_pack",
            "unfilled_placeholder",
            "Masih ada teks placeholder template yang belum diisi.",
            ph_match.group(0),
        )

    sections = _split_social_sections(markdown_text)
    if not sections:
        # Audit whole document as generic caption block
        sections = {"social_pack": markdown_text}

    above_fold_samples: dict[str, str] = {}

    for plat, body in sections.items():
        # Determine primary caption/description text for emoji & slop checks
        if plat == "youtube":
            yt_title = _extract_subsection(body, "title")
            yt_desc = _extract_subsection(body, "description") or body
            if yt_title:
                first_title_line = next((ln.strip() for ln in yt_title.splitlines() if ln.strip()), "")
                above_fold_samples[plat] = first_title_line
                if len(first_title_line) > yt_max_title:
                    _add_issue(
                        issues,
                        "WARN",
                        "youtube_title",
                        "youtube_title_too_long",
                        f"Judul YouTube {len(first_title_line)} karakter (target <= {yt_max_title} karakter agar tidak terpotong di mobile).",
                        first_title_line,
                    )
            check_text = f"{yt_title}\n{yt_desc}".strip()
        else:
            caption_block = _extract_subsection(body, "caption") or body
            # First 110 chars excluding hashtag-only lines
            non_tag_lines = [ln.strip() for ln in caption_block.splitlines() if ln.strip() and not ln.strip().startswith("#")]
            joined_caption = " ".join(non_tag_lines)
            above_fold_samples[plat] = joined_caption[:110]
            check_text = body

            # Emoji wall check on caption block
            emojis = EMOJI_PATTERN.findall(caption_block)
            if len(emojis) > max_emojis:
                _add_issue(
                    issues,
                    "WARN",
                    plat,
                    "emoji_wall",
                    f"Terlalu banyak emoji ({len(emojis)}; batas Anti-Slop maksimal {max_emojis} emoji per caption).",
                    "".join(emojis),
                )

        # Hashtag analysis per platform
        tags = HASHTAG_PATTERN.findall(body)
        # Filter out #shorts from count for YouTube title/desc
        niche_tags = [t for t in tags if t.lower() != "#shorts"]
        low_tags = [t.lower() for t in niche_tags]

        for t in niche_tags:
            if t.lower() in banned_tags:
                _add_issue(
                    issues,
                    "ERROR",
                    plat,
                    "banned_spam_hashtag",
                    f"Hashtag spam/generik terdeteksi: {t} (dilarang oleh aturan Social SEO 2026-2027).",
                    t,
                )

        if not allow_no_series_tag and series_tag.lower() not in low_tags:
            _add_issue(
                issues,
                "ERROR",
                plat,
                "missing_series_hashtag",
                f"Tag serial wajib {series_tag} tidak ditemukan di bagian {plat}.",
            )

        if len(niche_tags) < min_tags or len(niche_tags) > max_tags:
            _add_issue(
                issues,
                "WARN",
                plat,
                "hashtag_count_out_of_range",
                f"Jumlah niche hashtag di {plat} = {len(niche_tags)} (target {min_tags}-{max_tags} tag spesifik termasuk {series_tag}).",
                " ".join(niche_tags),
            )

        # Banned phrases
        low_text = check_text.lower()
        for phrase in banned_phrases:
            if phrase.lower() in low_text:
                _add_issue(
                    issues,
                    "ERROR",
                    plat,
                    "banned_social_phrase",
                    f"Frasa social slop terdeteksi: '{phrase}'.",
                    phrase,
                )

        # Regex slop patterns
        for rule in regex_rules:
            pat = rule.get("pattern", "")
            if pat and re.search(pat, check_text, flags=re.IGNORECASE):
                m = re.search(pat, check_text, flags=re.IGNORECASE)
                _add_issue(
                    issues,
                    "ERROR",
                    plat,
                    rule.get("id", "social_slop"),
                    rule.get("message", "Pola social slop terdeteksi."),
                    m.group(0) if m else "",
                )

    return issues, above_fold_samples


def audit_three_way_keywords(
    keywords: list[str],
    storyboard: dict | None,
    above_fold_samples: dict[str, str],
) -> list[dict]:
    issues: list[dict] = []
    kws = [k.strip().lower() for k in keywords if k.strip()]
    if not kws:
        return issues

    if storyboard:
        vo_blob = " ".join(
            [str(storyboard.get("project_title", ""))]
            + [str(s.get("vo_text", "")) for s in storyboard.get("shots", [])]
        ).lower()
        if not any(kw in vo_blob for kw in kws):
            _add_issue(
                issues,
                "WARN",
                "keyword_match",
                "missing_keyword_in_vo",
                f"3-Way Keyword Match: belum ada keyword utama ({', '.join(kws)}) yang muncul di judul/VO storyboard.",
            )

    if above_fold_samples:
        for plat, sample in above_fold_samples.items():
            low_sample = sample.lower()
            if sample and not any(kw in low_sample for kw in kws):
                _add_issue(
                    issues,
                    "WARN",
                    f"keyword_match:{plat}",
                    "missing_keyword_above_fold",
                    f"3-Way Keyword Match: 110 karakter pertama/judul {plat} belum memuat keyword utama ({', '.join(kws)}).",
                    sample,
                )

    return issues


def compute_verdict(issues: list[dict]) -> dict:
    errors = sum(1 for i in issues if i["severity"] == "ERROR")
    warns = sum(1 for i in issues if i["severity"] == "WARN")
    score = max(0, 100 - errors * 15 - warns * 5)
    if errors > 0:
        status = "FAIL"
    elif score < 80:
        status = "WARN"
    else:
        status = "PASS"
    return {
        "status": status,
        "score": score,
        "errors": errors,
        "warnings": warns,
    }


def main() -> int:
    _configure_stdio()
    ap = argparse.ArgumentParser(
        description="Deterministic Anti-Slop & Social SEO linter for YaxStudio storyboard.json and social_pack.md."
    )
    ap.add_argument("--storyboard", default="", help="Path to project/storyboard.json to audit VO narrative craft.")
    ap.add_argument("--social-pack", default="", help="Path to output/social_pack.md to audit captions and hashtags.")
    ap.add_argument("--keywords", default="", help="Comma-separated primary keywords for 3-Way Keyword Match verification.")
    ap.add_argument("--allow-no-series-tag", action="store_true", help="Do not require #KalamanaBercerita series hashtag.")
    ap.add_argument("--strict", action="store_true", help="Exit with code 1 on warnings as well as errors.")
    ap.add_argument("--json", action="store_true", help="Output audit report as JSON.")
    args = ap.parse_args()

    if not args.storyboard and not args.social_pack:
        ap.error("Provide at least one of --storyboard or --social-pack.")

    narrative_cfg = _load_json(NARRATIVE_CONFIG_PATH)
    social_cfg = _load_json(SOCIAL_CONFIG_PATH)

    all_issues: list[dict] = []
    story_data = None
    above_fold: dict[str, str] = {}

    if args.storyboard:
        sb_path = Path(args.storyboard)
        if not sb_path.exists():
            print(f"[ERROR] Storyboard not found: {sb_path}", file=sys.stderr)
            return 2
        story_data = _load_json(sb_path)
        all_issues.extend(audit_storyboard(story_data, narrative_cfg))

    if args.social_pack:
        sp_path = Path(args.social_pack)
        if not sp_path.exists():
            print(f"[ERROR] Social pack not found: {sp_path}", file=sys.stderr)
            return 2
        md_text = sp_path.read_text(encoding="utf-8")
        sp_issues, above_fold = audit_social_pack(
            md_text,
            social_cfg,
            allow_no_series_tag=args.allow_no_series_tag,
        )
        all_issues.extend(sp_issues)

    if args.keywords:
        kws = [k.strip() for k in args.keywords.replace(";", ",").split(",") if k.strip()]
        all_issues.extend(audit_three_way_keywords(kws, story_data, above_fold))

    verdict = compute_verdict(all_issues)
    report = {
        "verdict": verdict,
        "issues": all_issues,
    }

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"[ANTI-SLOP AUDIT] {verdict['status']} | Score: {verdict['score']}/100 "
            f"(errors={verdict['errors']}, warnings={verdict['warnings']})"
        )
        if not all_issues:
            print("  Clean! Tidak ada pola AI-slop, engagement bait, atau hashtag spam yang terdeteksi.")
        else:
            for item in all_issues:
                snip = f" | \"{item['snippet']}\"" if item["snippet"] else ""
                print(f"  - [{item['severity']}] ({item['scope']} / {item['rule_id']}) {item['message']}{snip}")

    if verdict["status"] == "FAIL":
        return 1
    if args.strict and verdict["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
