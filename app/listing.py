"""What the lists share: the filters in the address, "favorites only" and pages."""
import math

from flask import request, session, url_for


PAGE_SIZE = 50  # highlights on each page of a long list
# The filter menu's choice is kept in the address of the page it was made on, so it
# stays there and doesn't follow to the other pages.
PAGE_FILTERS = {"fav": {"yes": True, "no": False}, "read": {"read": True, "unread": False}}


def page_filters():
    """(favorite_filter, read_filter) from the page's address. None means off."""
    return tuple(values.get(request.args.get(name)) for name, values in PAGE_FILTERS.items())


def filter_args():
    """The filters in the page's address, for links that stay on the page."""
    return {
        name: request.args[name]
        for name, values in PAGE_FILTERS.items()
        if request.args.get(name) in values
    }


def url_without_filters():
    """This page with its filters off, from the first page of results."""
    kept = {k: v for k, v in request.args.items() if k not in PAGE_FILTERS and k != "page"}
    return url_for(request.endpoint, **request.view_args, **kept)


def page_url(number):
    """This page of a long list, at another of its page numbers."""
    # url_for reads names starting with "_" as its own options.
    kept = {k: v for k, v in request.args.items() if v and not k.startswith("_") and k != "endpoint"}
    return url_for(request.endpoint, **{**kept, **request.view_args, "page": number})


def paged(items):
    """(the items on the page the address asks for, {page, page_count}). Paged after the
    filters and sorting, so every page but the last is full."""
    page_count = max(1, math.ceil(len(items) / PAGE_SIZE))
    page = min(max(request.args.get("page", 1, type=int), 1), page_count)
    start = (page - 1) * PAGE_SIZE
    return items[start:start + PAGE_SIZE], {"page": page, "page_count": page_count}


def paged_books(books):
    """paged() for highlights grouped by book. A book that runs over a page break is
    headed on both pages."""
    shown, pages = paged([(book_id, a) for book_id, book in books.items() for a in book["annotations"]])
    on_page = {}
    for book_id, annotation in shown:
        on_page.setdefault(book_id, {**books[book_id], "annotations": []})["annotations"].append(annotation)
    return on_page, pages


def favorites_only_filter():
    """The favorite filter set by the star in the navigation bar."""
    return True if session.get("favorites_only") else None


def listing_filters():
    """page_filters() for the pages the star narrows too. It wins over the menu's
    favorite filter, so the two can't combine into a page that is always empty."""
    favorite_filter, read_filter = page_filters()
    return favorites_only_filter() or favorite_filter, read_filter
