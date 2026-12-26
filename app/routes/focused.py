"""Focused view, and the context view inside it."""
from flask import Blueprint, abort, redirect, render_template, request, session, url_for

from app import context as book_context
from app.listing import favorites_only_filter
from app.models.book_text import get_book_sections
from app.models.books import book_order, get_book_annotations, get_saved_place
from app.models.highlights import get_highlight_source
from app.models.lists import get_archived_annotations, get_focus_sequence
from app.models.reviewing import get_review_info
from app.models.similar import get_related_annotations
from app.utils import read_setting, save_place


bp = Blueprint("focused", __name__)


def _position(annotations, requested, one_book):
    """Where `requested` belongs in the list focused view steps through: the order of
    the book for one book, newest first for all of them."""
    if one_book:
        return sum(book_order(a) <= book_order(requested) for a in annotations)
    return sum(a["timestamp"] > requested["timestamp"] for a in annotations)


def _excerpt(annotation, earlier, later):
    """`annotation`, from get_highlight_source, in the surrounding text of its book.
    `problem` says why there is none."""
    view = {"paragraphs": [], "has_before": False, "has_after": False,
            "approximate": False, "problem": None}
    sections = get_book_sections(annotation["book_id"], annotation["format"])
    if annotation["book_id"] < 0:
        view["problem"] = "Context is only available for highlights from books in your Calibre library."
    elif not sections:
        view["problem"] = "This book's text hasn't been extracted yet. Deploy again, or run tools.extract_context."
    else:
        first, more = read_setting("context_chars"), read_setting("context_more_chars")
        found = book_context.locate(
            sections, annotation["text"], annotation["spine_index"], annotation["start_cfi"]
        )
        if found is None:
            view["problem"] = "Couldn't find this passage in the book's text. The file may have changed."
        else:
            view["paragraphs"], view["has_before"], view["has_after"] = book_context.excerpt(
                found,
                before=first + earlier * more,
                after=first + later * more,
            )
            view["approximate"] = not found["exact"]
    return view


@bp.route("/focused", methods=["GET"])
def focused_view():
    book_id = request.args.get("book_id", type=int)
    annotation_id = request.args.get("annotation_id")
    index = request.args.get("index", 0, type=int)
    # archived=1 (from the archived page) steps through archived highlights only.
    # None keeps it out of the URLs otherwise.
    archived = 1 if request.args.get("archived", type=int) else None
    # context=1 shows the highlight inside the text of its book. The arrows keep it.
    context = 1 if request.args.get("context", type=int) else None
    # Entering the view turns "favorites only" off. Links within it carry stay=1, so it
    # can be turned on there. The archive is never narrowed, and leaves it alone.
    if not archived and not request.args.get("stay"):
        session.pop("favorites_only", None)
    favorite_filter = None if archived else favorites_only_filter()
    # near=<id> starts at that highlight, or where it would be if it isn't in the list.
    near = request.args.get("near")

    if archived:
        books = get_archived_annotations()
        if book_id:
            book = books.get(book_id, {"book_title": "this book", "annotations": []})
            annotations, book_title = book["annotations"], book["book_title"]
        else:
            annotations = [a for book in books.values() for a in book["annotations"]]
            book_title = "All Books"
    elif book_id:
        book_data = get_book_annotations(book_id, favorite_filter)
        if book_data is None:
            abort(404)
        annotations = book_data["annotations"]
        book_title = book_data["book_title"]
    else:
        annotations = get_focus_sequence(favorite_filter)  # ids only, see below
        book_title = "All Books"
    # One book is stepped through as it reads; all books, newest first.
    if book_id:
        annotations = sorted(annotations, key=book_order)
    elif archived:  # grouped by book; the rest already come newest first
        annotations = sorted(annotations, key=lambda a: a["timestamp"], reverse=True)

    if annotation_id:
        index = next((i for i, a in enumerate(annotations) if a["id"] == annotation_id), None)
        if index is None:
            # Asked for by name, so shown even if the archive leaves it out.
            requested = get_highlight_source(annotation_id)
            if requested is None:
                abort(404)
            index = _position(annotations, requested, one_book=bool(book_id))
            annotations = [*annotations[:index], requested, *annotations[index:]]
    elif near:
        index = next((i for i, a in enumerate(annotations) if a["id"] == near), None)
        if index is None:
            source = get_highlight_source(near)
            index = _position(annotations, source, one_book=bool(book_id)) if source else 0
    elif book_id and not archived and "index" not in request.args:
        # A book opens where stepping through it last stopped.
        saved = get_saved_place(book_id)
        if saved:
            index = next((i for i, a in enumerate(annotations) if a["id"] == saved["id"]), None)
            if index is None:
                index = _position(annotations, saved, one_book=True)  # the one after it

    def star_next(highlight):
        """Where pressing the star leads: this view again, at the same place."""
        if archived:
            return None
        return url_for("focused.focused_view", book_id=book_id, near=highlight, context=context, stay=1)

    if not annotations:
        return render_template(
            "focused_empty.html", book_title=book_title, archived=archived, star_next=star_next(near),
        )

    total = len(annotations)
    index = max(0, min(index, total - 1))
    current_annotation = annotations[index]
    if "text" not in current_annotation:  # from get_focus_sequence
        current_annotation = get_highlight_source(current_annotation["id"])

    # Only stepping moves the place in a book: a glance at one highlight, from a search
    # result or a related passage, leaves it where it was.
    keeps_place = bool(book_id) and not archived
    if keeps_place and request.args.get("moved") and current_annotation["book_id"] == book_id:
        save_place(current_annotation["id"])

    # The arrows name highlights, not positions: a position shifts when a highlight
    # leaves the list, or when the one on screen was never part of it.
    steps = {"first": 0, "prev": max(index - 1, 0), "next": min(index + 1, total - 1), "last": total - 1}
    arrows = {
        name: url_for("focused.focused_view", book_id=book_id, archived=archived,
                      annotation_id=annotations[step]["id"], context=context,
                      moved=1 if keeps_place else None, stay=1)
        for name, step in steps.items()
    }

    excerpt = None
    if context:
        # How many times each side has been widened.
        steps_out = {side: max(0, min(request.args.get(side, 0, type=int), book_context.MAX_MORE))
                     for side in ("earlier", "later")}
        excerpt = _excerpt(get_highlight_source(current_annotation["id"]), **steps_out)
        here = {"book_id": book_id, "archived": archived, "annotation_id": current_annotation["id"], "stay": 1}
        excerpt["hide_url"] = url_for("focused.focused_view", **here)
        for side, has_side in (("earlier", "has_before"), ("later", "has_after")):
            wider = {name: n or None for name, n in steps_out.items()}
            wider[side] = steps_out[side] + 1
            excerpt[f"{side}_url"] = (
                url_for("focused.focused_view", **here, context=1, **wider)
                if excerpt[has_side] and steps_out[side] < book_context.MAX_MORE else None
            )

    related = get_related_annotations(current_annotation["id"], favorite_filter)

    return render_template(
        "focused.html",
        related=related,
        # The highlight in focus colors the words it shares as the cards do.
        word_colors=related[0]["word_colors"] if related else {},
        star_next=star_next(current_annotation["id"]),
        annotation=current_annotation,
        review=get_review_info(current_annotation["id"]),
        index=index,
        total=total,
        arrows=arrows,
        excerpt=excerpt,
        context=context,
        book_id=book_id,
        book_title=book_title,
        archived=archived,
    )


@bp.route("/focus/<annotation_id>", methods=["GET"])
def focus_annotation(annotation_id):
    book_id = request.args.get("book_id", type=int)
    archived = request.args.get("archived", type=int)
    stay = request.args.get("stay", type=int)
    return redirect(
        url_for("focused.focused_view", book_id=book_id, annotation_id=annotation_id, archived=archived, stay=stay)
    )
