"""Highlights as a Markdown or JSON file, from models.lists.get_export_books."""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.utils import fold_text


def to_json(books, zone_name, now):
    zone = ZoneInfo(zone_name)

    def stamp(value):
        return datetime.fromtimestamp(value, zone).isoformat(timespec="seconds") if value else None

    data = {
        "exported_at": stamp(now),
        "books": [
            {**book, "highlights": [
                {**h, "highlighted_at": stamp(h["highlighted_at"]), "last_read": stamp(h["last_read"])}
                for h in book["highlights"]
            ]}
            for book in books
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def to_markdown(books, zone_name):
    zone = ZoneInfo(zone_name)
    blocks = ["# Capsule export"]
    for book in books:
        blocks.append(f"## {_one_line(book['title'])}")
        if book["authors"]:
            blocks.append(f"*{_one_line(book['authors'])}*")
        for h in book["highlights"]:
            blocks.append("\n".join(f"> {line}".rstrip() for line in h["text"].strip().splitlines()))
            if h["note"]:
                blocks.append(f"**Note:** {h['note'].strip()}")
            if h["capsule_note"]:
                blocks.append(f"**Note written in Capsule:** {h['capsule_note'].strip()}")
            details = [
                datetime.fromtimestamp(h["highlighted_at"], zone).strftime("%Y-%m-%d"),
                _one_line(h["chapter"]),
                "favorite" if h["favorite"] else "",
                "archived" if h["archived"] else "",
                f"tags: {', '.join(h['tags'])}" if h["tags"] else "",
            ]
            blocks.append(" · ".join(part for part in details if part))
    return "\n\n".join(blocks) + "\n"


def _one_line(text):
    return " ".join((text or "").split())


def filename(extension, about, now, zone_name):
    """Such as capsule-2026-01-31.md, or capsule-<book or tag>-2026-01-31.json."""
    slug = re.sub(r"[\W_]+", "-", fold_text(about)).strip("-")[:60].strip("-")
    day = datetime.fromtimestamp(now, ZoneInfo(zone_name)).date().isoformat()
    return "-".join(part for part in ("capsule", slug, day) if part) + f".{extension}"
