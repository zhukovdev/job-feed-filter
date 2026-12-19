#!/usr/bin/env python3
"""Filter a Telegram channel export (result.json) with a set of rules.

Usage:
    python filter_posts.py [--input result.json] [--output filtered.txt] [--min-date 2026-12-01]
"""

import argparse
import json
import re
from pathlib import Path


def extract_text(node) -> str:
    """Recursively assemble text from Telegram export text field, preserving hrefs."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(extract_text(item) for item in node)
    if isinstance(node, dict):
        inner = extract_text(node.get("text", ""))
        href = node.get("href")
        if href:
            href_clean = href.strip()
            if href_clean and href_clean not in inner:
                # Avoid redundant mailto: prefix duplication if email is already the text
                if href_clean.startswith("mailto:") and href_clean[7:] in inner:
                    return inner
                return f"{inner} ({href_clean})"
        return inner
    return str(node)


def extract_rich_message(rich) -> str:
    """Fallback extractor for Telegram rich_message blocks when text is empty."""
    if not rich:
        return ""
    if isinstance(rich, str):
        return rich
    if isinstance(rich, list):
        return "\n".join(filter(None, (extract_rich_message(x) for x in rich)))
    if isinstance(rich, dict):
        rtype = rich.get("type")
        if rtype == "plain":
            return str(rich.get("text", ""))
        if rtype == "text_link":
            inner = extract_rich_message(rich.get("text"))
            href = (rich.get("href") or "").strip()
            return f"{inner} ({href})" if href and href not in inner else inner
        if rtype == "concat":
            return "".join(extract_rich_message(x) for x in rich.get("text", []))
        parts = []
        for k in ("title", "subtitle", "text", "items", "blocks", "content"):
            val = rich.get(k)
            if isinstance(val, (dict, list)):
                s = extract_rich_message(val)
                if s:
                    parts.append(s)
        return "\n".join(parts)
    return ""


def extract_buttons(msg: dict) -> str:
    """Extract URLs or callback hints from inline_bot_buttons if present."""
    buttons = msg.get("inline_bot_buttons")
    if not buttons or not isinstance(buttons, list):
        return ""
    parts = []
    for row in buttons:
        if isinstance(row, list):
            for btn in row:
                if isinstance(btn, dict):
                    b_text = btn.get("text", "").strip()
                    b_url = (btn.get("data") or btn.get("url") or "").strip()
                    if b_url:
                        parts.append(f"[Кнопка: {b_text} -> {b_url}]")
                    elif b_text:
                        parts.append(f"[Кнопка: {b_text}]")
    return "\n".join(parts)


# 1. Channel promo & paid subscriptions
PROMO_RE = re.compile(
    r"(?i)(?:@tribute\b|t\.me/tribute\b|подписк[аиу]\s+на\s+закрыт|"
    r"разместить\s+вакансию\s+в\s+канале)"
)

# 2. RF restrictions
NO_RF_RE = re.compile(
    r"(?i)(?:"
    r"\bне\s+рф\b|\bвне\s+рф\b|\bкроме\s+рф\b|\bне\s+из\s+рф\b|\bбез\s+рф\b|"
    r"за\s+пределами\s+рф|не\s+работаем\s+с\s+(?:резидентами\s+)?рф|"
    r"не\s+рассматриваем\s+(?:кандидатов\s+)?из\s+рф|"
    r"локация[:\s]+[^\n]*(?:не\s+рф|вне\s+рф|кроме\s+рф)|"
    r"\beu\s+only\b|\beurope\s+only\b|\brelocation\s+only\b|\bonly\s+relocation\b|"
    r"\boutside\s+(?:of\s+)?(?:russia|rf)\b|\bno\s+rf\b|\bnot\s+russia\b"
    r")"
)

# Mandatory C1/C2 English (checks both Latin C and Cyrillic С)
ENGLISH_C1_LINE_RE = re.compile(
    r"(?i)(?:английск[а-яё]*|english)[^\n]{0,60}?(?<![a-zа-яё0-9])[cс][12]\+?(?![a-zа-яё0-9])|"
    r"(?<![a-zа-яё0-9])[cс][12]\+?[^\n]{0,40}?(?:английск[а-яё]*|english)"
)
OPTIONAL_MARKER_RE = re.compile(
    r"(?i)(?:будет\s+плюсом|будет\s+преимуществом|желательн|не\s*обязательн|плюсом\s+будет)"
)

# 3. Non-profile stack in header / start of post
# Checked against hashtags + title/opening lines of the post
HEADER_NON_PROFILE_PATTERNS = [
    ("1C", re.compile(r"(?i)(?:^|[\s#/(«\"'])1[сc](?:$|[\s#/)\-,.:»\"'])")),
    ("Java", re.compile(r"(?i)(?:^|[\s#/(])java\b(?!\s*script)")),
    ("Kotlin", re.compile(r"(?i)(?:^|[\s#/(])kotlin\b")),
    (
        "Go/Golang",
        re.compile(
            r"(?i)\bgolang\b|#go\b|\bgo[\s/-]*(?:разработчик|developer|engineer|backend|бэкенд)"
            r"|(?:developer|engineer|разработчик)[\s(/,-]+go\b"
        ),
    ),
    ("Go (case-sensitive)", re.compile(r"(?:^|[\s/(])Go(?:$|[\s/),\-.])")),
    (
        "C/C++",
        re.compile(
            r"(?i)(?:c\+\+|#cpp\b|\bc/c\+\+|\bembedded\s+c\b|"
            r"(?:^|[\s#/(])c\b[\s/-]*(?:разработчик|developer|engineer))"
        ),
    ),
    ("Ruby", re.compile(r"(?i)(?:^|[\s#/(])(?:ruby|rails|ror)\b")),
    ("PHP", re.compile(r"(?i)(?:^|[\s#/(])(?:php|laravel|symfony|bitrix|битрикс)\b")),
    ("Flutter", re.compile(r"(?i)(?:^|[\s#/(])(?:flutter|dart)\b")),
    ("Swift/iOS", re.compile(r"(?i)(?:^|[\s#/(])(?:swift|ios)\b")),
    (
        "DevOps/SRE/K8s",
        re.compile(r"(?i)(?:^|[\s#/(])(?:devops|sre|kubernetes|k8s)\b"),
    ),
        (
            "QA",
            re.compile(
                r"(?i)(?:^|[\s#/(])(?:qa|aqa|тестировщик[а-яё]*|quality\s+assurance)\b"
            ),
        ),
    (
        "Quant/ML Research",
        re.compile(
            r"(?i)(?:\bquant\b|quantitative|\bml[\s-]*research(?:er)?\b|research\s+scientist)"
        ),
    ),
    (
        "CTO/Team Lead/Head of",
        re.compile(
            r"(?i)(?:\bcto\b|\bteam\s*lead\b|тимлид|тим\s+лид|\bhead\s+of\b)"
        ),
    ),
]


def is_russian(text: str) -> bool:
    cyr = len(re.findall(r"[а-яА-ЯёЁ]", text))
    lat = len(re.findall(r"[a-zA-Z]", text))
    if cyr < 20:
        return False
    # Allow tech terms in Latin, but require substantial Cyrillic prose
    return (cyr / max(1, cyr + lat)) >= 0.25


def has_mandatory_c1(text: str) -> bool:
    for line in text.splitlines():
        if ENGLISH_C1_LINE_RE.search(line):
            # If the line explicitly marks B2-C1 (where B2 is acceptable), keep it unless C1 is required
            if re.search(r"(?i)\bb2\s*[-–/]\s*[cс]1\b", line):
                continue
            if OPTIONAL_MARKER_RE.search(line):
                continue
            return True
    return False


def get_header_zone(text: str) -> str:
    """Return opening header lines (hashtags + role title + first meta lines)."""
    non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Inspect up to the first 3 non-empty lines (typically hashtags, title, company/role line),
    # capped at 260 chars so body mentions like 'интеграция с 1С' or 'в команде есть QA' aren't dropped.
    header_lines = []
    total_len = 0
    for ln in non_empty[:3]:
        header_lines.append(ln)
        total_len += len(ln)
        if total_len >= 260:
            break
    return "\n".join(header_lines)


def filter_messages(messages: list[dict], min_date: str) -> tuple[list[dict], dict]:
    stats = {
        "in_date_range": 0,
        "empty": 0,
        "promo": 0,
        "not_russian": 0,
        "no_rf": 0,
        "english_c1": 0,
        "non_profile_stack": 0,
        "kept": 0,
    }
    kept = []

    for m in messages:
        date = m.get("date", "")
        if date < min_date:
            continue
        stats["in_date_range"] += 1

        body = extract_text(m.get("text")).strip()
        if not body and m.get("rich_message"):
            body = extract_rich_message(m.get("rich_message")).strip()
        btns = extract_buttons(m)
        full_text = f"{body}\n{btns}".strip() if btns else body

        if not full_text:
            stats["empty"] += 1
            continue

        if PROMO_RE.search(full_text):
            stats["promo"] += 1
            continue

        if not is_russian(body):
            stats["not_russian"] += 1
            continue

        if NO_RF_RE.search(full_text):
            stats["no_rf"] += 1
            continue

        if has_mandatory_c1(full_text):
            stats["english_c1"] += 1
            continue

        header = get_header_zone(body)
        matched_stack = None
        for label, pat in HEADER_NON_PROFILE_PATTERNS:
            if pat.search(header):
                matched_stack = label
                break
        if matched_stack:
            stats["non_profile_stack"] += 1
            continue

        stats["kept"] += 1
        kept.append(
            {
                "id": m.get("id"),
                "date": date,
                "text": full_text,
            }
        )

    return kept, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", default="result.json")
    parser.add_argument("--output", default="filtered.txt")
    parser.add_argument("--min-date", default="2026-12-01", help="YYYY-MM-DD")
    args = parser.parse_args()
    src = Path(args.input)
    out = Path(args.output)

    with src.open("r", encoding="utf-8") as f:
        data = json.load(f)

    raw_entries = data.get("messages", [])
    messages = [m for m in raw_entries if m.get("type") == "message"]
    dates = [m.get("date", "") for m in messages if m.get("date")]

    date_range = f"{min(dates)} .. {max(dates)}" if dates else "n/a"
    min_date = args.min_date
    kept, stats = filter_messages(messages, min_date)

    # Sort from newest to oldest
    kept.sort(key=lambda x: (x["date"], x["id"] or 0), reverse=True)

    blocks = []
    blocks.append(
        f"# Отфильтрованные посты (дата >= {min_date})\n"
        f"# Всего записей в messages: {len(raw_entries)} | type=='message': {len(messages)}\n"
        f"# Диапазон дат во входном файле: {date_range}\n"
        f"# Постов в выбранном периоде (>= {min_date}): {stats['in_date_range']} | Прошло фильтр: {len(kept)}\n"
    )
    for item in kept:
        blocks.append(
            f"================================================================================\n"
            f"ID: {item['id']} | DATE: {item['date']}\n"
            f"--------------------------------------------------------------------------------\n"
            f"{item['text']}\n"
        )

    out.write_text("\n".join(blocks), encoding="utf-8")

    print(f"Total entries in messages: {len(raw_entries)}")
    print(f"Total type=='message': {len(messages)}")
    print(f"Date range: {date_range}")
    print(f"Used cutoff: {min_date}")
    print("Filter stats:", json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"Saved {len(kept)} posts to {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
