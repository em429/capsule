"""Load the highlights and favorites that the Readwise importer couldn't put in Calibre.

    python3 -m app.seed data/readwise_seed.json

Safe to run again: existing highlights are left alone, and a favorite that was
applied once is not re-applied, so unfavoriting something sticks. A highlight in
the app's trash stays there; one deleted from the trash does come back.
"""
import json
import sys

from app import app
from app.freeform import add_highlight
from app.utils import update_state


def apply_seed(path):
    """Returns (highlights in the file, favorites newly set)."""
    with open(path) as f:
        seed = json.load(f)
    for item in seed["freeform"]:
        add_highlight(
            item["kind"], item["title"], item["text"], item.get("notes"),
            timestamp=item["timestamp"], highlight_id=item["id"], source=item.get("source"),
        )

    def change(state):
        applied = 0
        for highlight_id in seed["favorites"]:
            entry = state.setdefault(highlight_id, {"favorite": False, "last_read": None})
            if not entry.get("seeded_favorite"):
                entry["favorite"] = entry["seeded_favorite"] = True
                applied += 1
        return applied

    return len(seed["freeform"]), update_state(change)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 -m app.seed path/to/readwise_seed.json")
    with app.app_context():
        highlights, favorites = apply_seed(sys.argv[1])
    print(f"{highlights} freeform highlights in the file, {favorites} favorites set")
