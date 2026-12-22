"""Changes to one highlight, made from its card."""
from flask import Blueprint, abort, get_template_attribute, jsonify, render_template, request

from app import freeform as freeform_store
from app.models.highlights import get_highlight_source
from app.templating import known_tags
from app.utils import (
    MAX_TAG_LENGTH,
    add_tags,
    clean_tags,
    exact_time,
    remove_tag,
    time_ago,
    toggle_archived,
    toggle_favorite,
    undo_last_read,
    update_last_read,
)


bp = Blueprint("highlights", __name__)


NOTE_LIMIT = 20000  # characters


@bp.route("/toggle_favorite/<annotation_id>", methods=["POST"])
def toggle_favorite_route(annotation_id):
    # Return the state the server actually stored, so a page open in two tabs
    # doesn't flip its button to the wrong value.
    return jsonify({"success": True, "is_favorite": toggle_favorite(annotation_id)})


@bp.route("/toggle_archived/<annotation_id>", methods=["POST"])
def toggle_archived_route(annotation_id):
    return jsonify({"success": True, "is_archived": toggle_archived(annotation_id)})


@bp.route("/update_last_read/<annotation_id>", methods=["POST"])
def update_last_read_route(annotation_id):
    new_timestamp = update_last_read(annotation_id)
    # Format on the server so the displayed time matches the one rendered into the page.
    return jsonify({
        "success": True,
        "new_timestamp": new_timestamp,
        "display": time_ago(new_timestamp),
        "title": exact_time(new_timestamp),
    })


@bp.route("/undo_last_read/<annotation_id>", methods=["POST"])
def undo_last_read_route(annotation_id):
    # The page names the mark it made, so a stale tab can't undo a newer one.
    marked_at = request.form.get("marked_at", type=float)
    if marked_at is None:
        abort(400)
    undone, last_read = undo_last_read(annotation_id, marked_at)
    if not undone:
        abort(409)
    return jsonify({
        "success": True,
        "last_read": last_read,
        "display": time_ago(last_read) if last_read else None,
        "title": exact_time(last_read) if last_read else None,
    })


def _tag_row(annotation_id, tags):
    """The answer to a tag change: the card's tag row as it now is, and every tag in use."""
    html = render_template("components/tags.html", tags=tags)
    return jsonify({"success": True, "html": html, "known_tags": known_tags()})


@bp.route("/tags/add/<annotation_id>", methods=["POST"])
def add_tags_route(annotation_id):
    names = clean_tags(request.form.get("tags", ""))
    if not names or any(len(name) > MAX_TAG_LENGTH for name in names):
        abort(400)
    return _tag_row(annotation_id, add_tags(annotation_id, names))


@bp.route("/tags/remove/<annotation_id>", methods=["POST"])
def remove_tag_route(annotation_id):
    return _tag_row(annotation_id, remove_tag(annotation_id, request.form.get("tag", "")))


@bp.route("/note/<annotation_id>", methods=["POST"])
def save_note(annotation_id):
    """Add, edit or (with an empty note) remove a highlight's note. Kept in Capsule."""
    note = request.form.get("note")
    if note is None:
        abort(400)
    note = note.replace("\r\n", "\n").strip()
    if len(note) > NOTE_LIMIT:
        abort(400)
    highlight = get_highlight_source(annotation_id)
    if highlight is None:
        abort(404)
    if highlight["book_id"] < 0:
        freeform_store.set_note(annotation_id, note)
    else:
        freeform_store.save_note_edit(annotation_id, note, highlight["calibre_note"])
    # The card's new notes, so the page can change in place: a reload would draw
    # other highlights on the front page.
    saved = get_highlight_source(annotation_id)
    return jsonify({
        "success": True,
        "html": get_template_attribute("macros.html", "note_block")(saved),
        "note": saved["notes"] or "",
    })


@bp.route("/trash/add/<annotation_id>", methods=["POST"])
def trash_add(annotation_id):
    """Put any highlight in the trash, from its card."""
    highlight = get_highlight_source(annotation_id)
    if highlight is None:
        abort(404)
    if highlight["book_id"] < 0:
        freeform_store.trash_highlight(annotation_id)
    else:
        freeform_store.trash_calibre_highlight(annotation_id)
    return jsonify({"success": True})
