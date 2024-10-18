from flask import Flask, render_template, jsonify, abort, request, url_for, redirect
from config import Config
from app.models import (
    get_random_annotations,
    get_books_with_annotations,
    get_book_annotations,
    get_favorited_annotations,
    get_all_annotations,
    get_recent_books,
    get_flashback_annotations,
    get_highlights_with_notes,
)
from app.utils import is_favorite, toggle_favorite, to_datetime, generate_calibre_url, increment_read_count, get_read_count

app = Flask(__name__)
app.config.from_object(Config)
app.jinja_env.filters["to_datetime"] = to_datetime
app.jinja_env.filters["generate_calibre_url"] = generate_calibre_url

def apply_filters(annotations, read_count_filter, favorite_filter):
    filtered_annotations = annotations
    if read_count_filter == 'unread':
        filtered_annotations = [a for a in filtered_annotations if a['read_count'] == 0]
    elif read_count_filter == 'read':
        filtered_annotations = [a for a in filtered_annotations if a['read_count'] > 0]
    
    if favorite_filter == 'favorite':
        filtered_annotations = [a for a in filtered_annotations if a['is_favorite']]
    elif favorite_filter == 'not_favorite':
        filtered_annotations = [a for a in filtered_annotations if not a['is_favorite']]
    
    return filtered_annotations

@app.route("/", methods=["GET"])
def index():
    annotations = get_random_annotations()
    for annotation in annotations:
        annotation["is_favorite"] = is_favorite(annotation["id"])
        annotation["read_count"] = get_read_count(annotation["id"])
    
    read_count_filter = request.args.get('read_count', 'all')
    favorite_filter = request.args.get('favorite', 'all')
    
    filtered_annotations = apply_filters(annotations, read_count_filter, favorite_filter)
    
    return render_template("index.html", annotations=filtered_annotations)

@app.route("/books", methods=["GET"])
def books_list():
    books = get_books_with_annotations()
    recent_books = get_recent_books()
    flashback_data = get_flashback_annotations()
    return render_template(
        "books.html",
        recent_books=recent_books,
        books=books,
        flashback_data=flashback_data,
    )

@app.route("/book/<int:book_id>", methods=["GET"])
def book_annotations(book_id):
    book_data = get_book_annotations(book_id)
    if book_data is None:
        abort(404)
    for annotation in book_data["annotations"]:
        annotation["is_favorite"] = is_favorite(annotation["id"])
        annotation["read_count"] = get_read_count(annotation["id"])
    
    read_count_filter = request.args.get('read_count', 'all')
    favorite_filter = request.args.get('favorite', 'all')
    
    book_data["annotations"] = apply_filters(book_data["annotations"], read_count_filter, favorite_filter)
    
    return render_template("book.html", book_data=book_data)

@app.route("/toggle_favorite/<int:annotation_id>", methods=["POST"])
def toggle_favorite_route(annotation_id):
    success = toggle_favorite(annotation_id)
    return jsonify({"success": success})

@app.route("/increment_read_count/<int:annotation_id>", methods=["POST"])
def increment_read_count_route(annotation_id):
    new_count = increment_read_count(annotation_id)
    return jsonify({"success": True, "new_count": new_count})

@app.route("/favorites", methods=["GET"])
def favorites():
    favorited_annotations = get_favorited_annotations()
    for book in favorited_annotations.values():
        for annotation in book["annotations"]:
            annotation["read_count"] = get_read_count(annotation["id"])
    
    read_count_filter = request.args.get('read_count', 'all')
    favorite_filter = request.args.get('favorite', 'all')
    
    for book in favorited_annotations.values():
        book["annotations"] = apply_filters(book["annotations"], read_count_filter, favorite_filter)
    
    return render_template("favorites.html", favorited_annotations=favorited_annotations)

@app.route("/focused", methods=["GET"])
def focused_view():
    book_id = request.args.get("book_id", type=int)
    annotation_id = request.args.get("annotation_id", type=int)
    index = request.args.get("index", 0, type=int)

    if book_id:
        book_data = get_book_annotations(book_id)
        if book_data is None:
            abort(404)
        annotations = book_data["annotations"]
        book_title = book_data["book_title"]
    else:
        annotations = get_all_annotations()
        book_title = "All Books"

    read_count_filter = request.args.get('read_count', 'all')
    favorite_filter = request.args.get('favorite', 'all')
    
    annotations = apply_filters(annotations, read_count_filter, favorite_filter)

    total = len(annotations)

    if annotation_id:
        index = next(
            (i for i, a in enumerate(annotations) if a["id"] == annotation_id), 0
        )
    elif index < 0:
        index = 0
    elif index >= total:
        index = total - 1

    current_annotation = annotations[index]
    current_annotation["is_favorite"] = is_favorite(current_annotation["id"])
    current_annotation["read_count"] = get_read_count(current_annotation["id"])

    return render_template(
        "focused.html",
        annotation=current_annotation,
        index=index,
        total=total,
        book_id=book_id,
        book_title=book_title,
    )

@app.route("/focus/<int:annotation_id>", methods=["GET"])
def focus_annotation(annotation_id):
    book_id = request.args.get("book_id", type=int)
    return redirect(
        url_for("focused_view", book_id=book_id, annotation_id=annotation_id)
    )

@app.route("/highlights_with_notes", methods=["GET"])
def highlights_with_notes():
    annotations = get_highlights_with_notes()
    for book in annotations.values():
        for annotation in book["annotations"]:
            annotation["read_count"] = get_read_count(annotation["id"])
    
    read_count_filter = request.args.get('read_count', 'all')
    favorite_filter = request.args.get('favorite', 'all')
    
    for book in annotations.values():
        book["annotations"] = apply_filters(book["annotations"], read_count_filter, favorite_filter)
    
    return render_template("highlights_with_notes.html", annotations=annotations)
