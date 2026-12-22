"""What templates can call, beyond what Flask gives them."""
from flask import Blueprint, g, request

from app import related as related_words
from app.listing import filter_args, page_url, url_without_filters
from app.models.book_text import get_context_books
from app.models.books import get_book_info
from app.routes.auth import csrf_token, logged_in
from app.utils import (
    all_tags,
    exact_time,
    generate_calibre_url,
    load_state,
    read_setting,
    split_matches,
    time_ago,
    to_datetime,
)


bp = Blueprint("templating", __name__)


def has_context(book_id):
    """Whether a tap on this book's highlights can open the context view. Looked up once per request."""
    if "context_books" not in g:
        g.context_books = get_context_books()
    return book_id in g.context_books


def known_tags():
    """Every tag in use, offered when typing one."""
    return all_tags(load_state())


def book_info(book_id):
    """(title, authors) of a highlight's book, for its share image. Looked up once per request."""
    if "book_info" not in g:
        g.book_info = get_book_info()
    return g.book_info[book_id]


# Pages listed under another page's navigation link.
NAV_SECTIONS = {
    "library.book_annotations": "library.books_list",
    "freeform.freeform_edit": "freeform.freeform",
    "review.review_session": "review.due",
    "tags.tag_page": "tags.tags",
    "tags.rename_tag_route": "tags.tags",
    "tags.delete_tag_route": "tags.tags",
}


def nav_section():
    """The endpoint of the navigation link to mark on this page, or None."""
    if request.endpoint == "focused.focused_view":
        if request.args.get("archived", type=int):
            return "library.archived"
        return "library.books_list" if request.args.get("book_id", type=int) else None
    if request.endpoint == "review.review_session" and "tag" in request.args:
        return "tags.tags"
    if request.endpoint == "review.review_session" and "book_id" in request.args:
        return "library.books_list"
    return NAV_SECTIONS.get(request.endpoint, request.endpoint)


bp.add_app_template_filter(to_datetime, "to_datetime")
bp.add_app_template_filter(time_ago, "time_ago")
bp.add_app_template_filter(exact_time, "exact_time")
bp.add_app_template_filter(generate_calibre_url, "generate_calibre_url")
bp.add_app_template_filter(split_matches, "split_matches")
bp.add_app_template_filter(related_words.mark, "split_shared")
bp.add_app_template_global(csrf_token, "csrf_token")
bp.add_app_template_global(logged_in, "logged_in")
bp.add_app_template_global(has_context, "has_context")
bp.add_app_template_global(known_tags, "known_tags")
bp.add_app_template_global(book_info, "book_info")
bp.add_app_template_global(nav_section, "nav_section")
bp.add_app_template_global(filter_args, "filter_args")
bp.add_app_template_global(url_without_filters, "url_without_filters")
bp.add_app_template_global(page_url, "page_url")
bp.add_app_template_global(read_setting, "setting")
