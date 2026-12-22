"""The trash: restoring and deleting for good."""
import math
import time

from flask import Blueprint, abort, redirect, render_template, request, url_for

from app import freeform as freeform_store
from app.models.trash import count_awaiting_calibre, get_trash_items
from app.utils import forget_state


bp = Blueprint("trash", __name__)


TRASH_OLD_DAYS = 30


def _trashed_before(items, cutoff):
    return [item for item in items if item["deleted_at"] < cutoff]


def _old_summary(items):
    """What the "delete old" button would remove, in words, such as "3 highlights" and
    "2 books"."""
    def count(number, noun):
        return f"{number} {noun}{'' if number == 1 else 's'}"

    places = [
        count(len(ids), noun)
        for kind, noun in (("book", "book"), ("other", "other item"))
        if (ids := {item["book_id"] for item in items if item["kind"] == kind})
    ]
    return count(len(items), "highlight"), " and ".join(places)


@bp.route("/trash", methods=["GET"])
def trash():
    items = get_trash_items()
    # The cutoff goes with the form, so that no more is deleted than was counted here.
    cutoff = time.time() - TRASH_OLD_DAYS * 86400
    old = _trashed_before(items, cutoff)
    return render_template(
        "trash.html", items=items, kinds=freeform_store.KINDS, cutoff=cutoff, days=TRASH_OLD_DAYS,
        old=_old_summary(old) if old else None,
        old_in_calibre=sum(item["book_id"] > 0 for item in old), awaiting=count_awaiting_calibre(),
    )


def _delete_for_good(highlight_ids):
    gone = freeform_store.delete_trashed(highlight_ids)
    forget_state(gone)
    return gone


@bp.route("/trash/<highlight_id>/restore", methods=["POST"])
def trash_restore(highlight_id):
    if not freeform_store.restore_highlight(highlight_id):
        abort(404)
    return redirect(url_for("trash.trash"))


@bp.route("/trash/<highlight_id>/delete", methods=["POST"])
def trash_delete(highlight_id):
    if not _delete_for_good([highlight_id]):
        abort(404)
    return redirect(url_for("trash.trash"))


@bp.route("/trash/delete_old", methods=["POST"])
def trash_delete_old():
    before = request.form.get("before", type=float)
    if before is None or not math.isfinite(before):
        abort(400)
    before = min(before, time.time() - TRASH_OLD_DAYS * 86400)
    old = _trashed_before(get_trash_items(), before)
    _delete_for_good([item["id"] for item in old])
    return redirect(url_for("trash.trash"))
