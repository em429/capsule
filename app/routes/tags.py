"""Tag pages, and renaming and deleting a whole tag."""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from app.listing import favorites_only_filter, paged_books
from app.models.reviewing import count_reviewable
from app.models.tags import count_tagged, get_tag_counts, get_tagged_annotations
from app.utils import MAX_TAG_LENGTH, clean_tags, delete_tag, find_tag, load_state, rename_tag


bp = Blueprint("tags", __name__)


@bp.route("/tags", methods=["GET"])
def tags():
    return render_template("tags.html", tag_counts=get_tag_counts())


@bp.route("/tag", methods=["GET"])
def tag_page():
    # The name is a query parameter, since a tag may hold "/" or be "..".
    asked = request.args.get("name", "")
    name, books = get_tagged_annotations(asked, favorites_only_filter())
    shown, pages = paged_books(books)
    return render_template(
        "tag.html", name=name or asked, in_use=name is not None, books=shown, all_books=books, **pages,
        review_counts=count_reviewable(favorites_only_filter(), tag=name) if name else (0, 0),
    )


def _tag_in_use(name):
    """The tag `name` means, as written. 404 if nothing has it."""
    return find_tag(load_state(), name) or abort(404)


def _tag_confirm(name, new_name=None):
    """Asks before a change to a tag that can't be taken back: deleting it, or with
    `new_name`, merging it into that one."""
    total, archived = count_tagged(name)
    return render_template(
        "tag_confirm.html", name=name, new_name=new_name, total=total, archived=archived,
        new_total=count_tagged(new_name)[0] if new_name else None,
    )


@bp.route("/tag/rename", methods=["POST"])
def rename_tag_route():
    name = _tag_in_use(request.form.get("name", ""))
    names = clean_tags(request.form.get("new_name", ""))
    if len(names) != 1 or len(names[0]) > MAX_TAG_LENGTH:
        abort(400)
    target = find_tag(load_state(), names[0])
    if target and target != name and not request.form.get("merge"):
        return _tag_confirm(name, new_name=target)
    return redirect(url_for("tags.tag_page", name=rename_tag(name, names[0])))


@bp.route("/tag/delete", methods=["GET", "POST"])
def delete_tag_route():
    # A page of its own rather than a browser prompt, so the count is current.
    name = _tag_in_use(request.values.get("name", ""))
    if request.method == "GET":
        return _tag_confirm(name)
    delete_tag(name)
    return redirect(url_for("tags.tags"))
