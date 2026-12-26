"""The pages that list highlights, search, stats and exports."""
import io
import time
from itertools import groupby

from flask import Blueprint, abort, current_app, render_template, request, send_file, session

from app import export as exporting
from app.listing import favorites_only_filter, listing_filters, paged, paged_books
from app.models.books import (
    get_book_annotations,
    get_books_with_annotations,
    get_recent_books,
    group_by_position,
)
from app.models.lists import (
    get_archived_annotations,
    get_export_books,
    get_favorited_annotations,
    get_highlights_with_notes,
    search_annotations,
)
from app.models.reviewing import count_reviewable, get_flashback_annotations, get_random_annotations
from app.models.stats import get_reading_history, get_review_stats
from app.review import BASE_INTERVAL_DAYS, MAX_INTERVAL_DAYS, MIN_WEIGHT, UNREAD_WEIGHT
from app.utils import VOCABULARY_TAG, fold_text


bp = Blueprint("library", __name__)


@bp.route("/", methods=["GET"])
def index():
    annotations = get_random_annotations(*listing_filters())
    return render_template("index.html", annotations=annotations)


@bp.route("/books", methods=["GET"])
def books_list():
    # "Books" and "Other items" share the list at the bottom; ?show=other picks the second.
    show = "other" if request.args.get("show") == "other" else "book"
    books = [b for b in get_books_with_annotations() if b["kind"] == show]
    recent_books = get_recent_books()
    flashback_data = get_flashback_annotations(favorites_only_filter())
    return render_template(
        "books.html",
        recent_books=recent_books,
        books=books,
        show=show,
        flashback_data=flashback_data
    )


@bp.route("/book/<int(signed=True):book_id>", methods=["GET"])
def book_annotations(book_id):
    book_data = get_book_annotations(book_id, *listing_filters())
    if book_data is None:
        abort(404)
    # ?sort=position lists the highlights as they come in the book. Offered only
    # when something on the page has a position to sort by.
    groups = group_by_position(book_data["annotations"])
    sortable = groups is not None
    by_position = sortable and request.args.get("sort") == "position"
    if not by_position:
        groups = [("", book_data["annotations"])]
    shown, pages = paged([(heading, a) for heading, annotations in groups for a in annotations])
    groups = [(heading, [a for _, a in run]) for heading, run in groupby(shown, key=lambda item: item[0])]
    return render_template(
        "book.html", book_data=book_data, groups=groups, sortable=sortable, by_position=by_position,
        **pages,
        review_counts=count_reviewable(favorites_only_filter(), book_id=book_id),
    )


@bp.route("/favorites", methods=["GET"])
def favorites():
    books = get_favorited_annotations()
    shown, pages = paged_books(books)
    return render_template("favorites.html", favorited_annotations=shown, all_books=books, **pages)


@bp.route("/archived", methods=["GET"])
def archived():
    shown, pages = paged_books(get_archived_annotations())
    return render_template("archived.html", archived_annotations=shown, **pages)


@bp.route("/highlights_with_notes", methods=["GET"])
def highlights_with_notes():
    shown, pages = paged_books(get_highlights_with_notes(*listing_filters()))
    return render_template("highlights_with_notes.html", annotations=shown, **pages)


@bp.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:200]
    book_title = request.args.get("book", "").strip()[:200]
    match_authors = request.args.get("authors") == "1"

    books = get_books_with_annotations()
    book_ids = None  # any book
    if book_title:
        # Titles come from the suggestions, or are typed, perhaps without accents. A whole
        # title picks that book, the exact one winning over one that only matches once
        # accents are dropped. Anything else takes every book whose title or author has it.
        wanted = fold_text(book_title)
        matches = [b for b in books if fold_text(b["book_title"]) == wanted]
        exact = [b for b in matches if b["book_title"].casefold() == book_title.casefold()]
        matches = (exact or matches)[:1] or [
            b for b in books if wanted in fold_text(b["book_title"]) or wanted in fold_text(b["authors"])
        ]
        book_ids = [b["book_id"] for b in matches]

    searched = bool(query or book_title)
    book_not_found = book_ids == []
    results = []
    if searched and not book_not_found:
        results = search_annotations(query, book_ids, *listing_filters(), match_authors)

    shown, pages = paged(results)

    return render_template(
        "search.html",
        query=query,
        book_title=book_title,
        match_authors=match_authors,
        books=books,
        searched=searched,
        book_not_found=book_not_found,
        results=shown,
        result_count=len(results),
        **pages,
    )


@bp.route("/favorites_only", methods=["POST"])
def favorites_only():
    if request.form.get("on") == "1":
        session["favorites_only"] = True
    else:
        session.pop("favorites_only", None)
    return "", 204


@bp.route("/stats", methods=["GET"])
def stats():
    # Unfiltered on purpose: the page describes the whole library.
    return render_template(
        "stats.html",
        vocabulary_tag=VOCABULARY_TAG,
        stats=get_review_stats(),
        history=get_reading_history(),
        base_interval=BASE_INTERVAL_DAYS,
        max_interval=MAX_INTERVAL_DAYS,
        unread_weight=UNREAD_WEIGHT,
        min_weight=MIN_WEIGHT,
    )


EXPORT_FORMATS = {"md": "text/markdown", "json": "application/json"}


@bp.route("/export", methods=["GET"])
def export():
    """A file of every highlight, or with book_id or tag, of that book's or tag's."""
    extension = request.args.get("format")
    if extension not in EXPORT_FORMATS:
        abort(400)
    book_id = request.args.get("book_id", type=int)
    tag = request.args.get("tag")
    books = get_export_books(book_id, tag)
    if not books and (book_id is not None or tag is not None):
        abort(404)
    zone, now = current_app.config["DIGEST_TIMEZONE"], time.time()
    if extension == "json":
        content = exporting.to_json(books, zone, now)
    else:
        content = exporting.to_markdown(books, zone)
    about = tag or (books[0]["title"] if book_id is not None else "")
    return send_file(
        io.BytesIO(content.encode()), mimetype=EXPORT_FORMATS[extension], as_attachment=True,
        download_name=exporting.filename(extension, about, now, zone),
    )
