"""The freeform page and editing its highlights."""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from app import freeform as freeform_store
from app.listing import favorites_only_filter
from app.models.lists import get_freeform_annotations
from app.routes.highlights import NOTE_LIMIT
from app.utils import (
    MAX_TAG_LENGTH,
    VOCABULARY_TAG,
    add_tags,
    clean_tags,
    fold_text,
    load_state,
    read_tags,
    set_tags,
)


bp = Blueprint("freeform", __name__)


def _freeform_form():
    """The submitted add/edit fields, and what is wrong with them (or None)."""
    values = {
        name: request.form.get(name, "").replace("\r\n", "\n").strip()
        for name in ("kind", "title", "text", "notes", "tags")
    }
    if values["kind"] not in freeform_store.KINDS:
        return values, "Pick a type."
    if not values["title"] or not values["text"]:
        return values, "A title and some text are required."
    if len(values["title"]) > 500 or len(values["text"]) > 20000 or len(values["notes"]) > NOTE_LIMIT:
        return values, "That is too long."
    if any(len(name) > MAX_TAG_LENGTH for name in clean_tags(values["tags"])):
        return values, f"A tag can be at most {MAX_TAG_LENGTH} characters."
    return values, None


def _freeform_page(template, values, error):
    collections = get_freeform_annotations()
    listed = get_freeform_annotations(favorites_only_filter())
    return render_template(
        template,
        collections=listed,
        titles=sorted({c["book_title"] for c in collections.values()}),
        kinds=freeform_store.KINDS,
        values=values,
        error=error,
    ), 400 if error else 200


def _tag_vocabulary(highlight_id, title):
    """A highlight saved to the Vocabulary collection gets the tag of the same name."""
    if fold_text(title) == VOCABULARY_TAG:
        add_tags(highlight_id, [VOCABULARY_TAG])


@bp.route("/freeform", methods=["GET", "POST"])
def freeform():
    if request.method == "GET":
        kept = {name: request.args.get(name, "") for name in ("kind", "title")}
        return _freeform_page("freeform.html", kept, None)
    values, error = _freeform_form()
    if error:
        return _freeform_page("freeform.html", values, error)
    tags = clean_tags(values.pop("tags"))
    highlight_id = freeform_store.add_highlight(**values)
    if tags:
        add_tags(highlight_id, tags)
    _tag_vocabulary(highlight_id, values["title"])
    # Keep the type and title filled in, for the next passage from the same source.
    return redirect(url_for("freeform.freeform", kind=values["kind"], title=values["title"]))


@bp.route("/freeform/<highlight_id>/edit", methods=["GET", "POST"])
def freeform_edit(highlight_id):
    stored = freeform_store.get_highlight(highlight_id)
    if stored is None:
        abort(404)
    if request.method == "GET":
        stored["tags"] = ", ".join(read_tags(load_state(), highlight_id))
        return _freeform_page("freeform_edit.html", stored, None)
    values, error = _freeform_form()
    if error:
        return _freeform_page("freeform_edit.html", values, error)
    tags = clean_tags(values.pop("tags"))
    freeform_store.update_highlight(highlight_id, **values)
    # A request without the field leaves the tags alone; an empty field removes them.
    if "tags" in request.form:
        set_tags(highlight_id, tags)
    _tag_vocabulary(highlight_id, values["title"])
    return redirect(url_for("freeform.freeform"))


@bp.route("/freeform/<highlight_id>/delete", methods=["POST"])
def freeform_delete(highlight_id):
    if freeform_store.get_highlight(highlight_id) is None:
        abort(404)
    freeform_store.trash_highlight(highlight_id)
    return redirect(url_for("freeform.freeform"))
