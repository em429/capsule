"""Related highlights, from a word index of the whole library."""
from app import related
from app.models.db import LibraryCache, fetch
from app.models.highlights import annotations_by_ids, matches_filters
from app.utils import load_state, read_archived, read_flags, read_setting, read_vocabulary


RELATED_WORDS = 6     # Shared words named for each, rarest first.
RELATED_COLORS = 7    # As many as `word_colors` in macros.html.


def _build_related_index():
    rows = fetch(
        """
        SELECT a.id, a.book, a.highlighted_text
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != '';
        """
    )
    return related.build_index(tuple(row) for row in rows)


related_cache = LibraryCache(_build_related_index)


def get_related_annotations(annotation_id, favorite_filter=None):
    """Up to the "related_count" setting of highlights from other books that share unusual words with this
    one, the most related first and at most one per book. Each has `shared_words`,
    `text_parts` (see related.mark) and `word_colors` (see related.color_words)."""
    wanted = read_setting("related_count")
    if not wanted:
        return []
    index = related_cache.get()
    state = load_state()
    shared_words, books, passages = {}, set(), set()
    for other, shared in related.rank(index, annotation_id):
        book_id = index.book_of[other]
        passage = index.passage_of[other]
        if book_id in books or passage in passages:
            continue
        if read_archived(state, other) or read_vocabulary(state, other):
            continue
        if not matches_filters(*read_flags(state, other), favorite_filter, None):
            continue
        books.add(book_id)
        passages.add(passage)
        shared_words[other] = shared[:RELATED_WORDS]
        if len(shared_words) == wanted:
            break

    colors = related.color_words(list(shared_words.values()), RELATED_COLORS)
    return [
        {
            **annotation,
            "shared_words": shared_words[annotation["id"]],
            "text_parts": related.mark(annotation["text"], shared_words[annotation["id"]]),
            "word_colors": colors,
        }
        for annotation in annotations_by_ids(list(shared_words))
    ]
