"""My Library: add books and read them in your browser.
Open:     http://127.0.0.1:5000
"""
import io
import sqlite3
import textwrap
from contextlib import closing
from pathlib import Path

from flask import Flask, abort, redirect, render_template_string, request, send_file, url_for

DB = Path(__file__).with_name("library.db")
PAGE_SIZE = 2500  # characters per reading page

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024  # 30 MB upload limit
app.config["MAX_FORM_MEMORY_SIZE"] = 10 * 1024 * 1024  # room for pasted books


def query(sql, args=()):
    with closing(sqlite3.connect(DB)) as con:
        con.row_factory = sqlite3.Row
        with con:
            return con.execute(sql, args).fetchall()


query("""CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, author TEXT,
    text TEXT, pdf BLOB, last_page INTEGER DEFAULT 1)""")


def get_book(book_id):
    rows = query("SELECT * FROM books WHERE id = ?", (book_id,))
    return rows[0] if rows else abort(404)


def paginate(text):
    """Split text into pages without cutting words, keeping line breaks."""
    pages, current = [], ""
    for line in text.splitlines():
        for piece in textwrap.wrap(line, PAGE_SIZE) or [""]:
            if current and len(current) + len(piece) > PAGE_SIZE:
                pages.append(current)
                current = ""
            current += piece + "\n"
    pages.append(current)
    return pages


LAYOUT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>John's Reading Room</title>
<style>
:root { color-scheme: light dark; --bg:#eef2ef; --card:#fff; --ink:#17241f; --accent:#1f6b52; --on:#fff; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#121a17; --card:#1c2723; --ink:#e3ece7; --accent:#7fcfae; --on:#0d1512; } }
body { max-width:42rem; margin:auto; padding:1rem; background:var(--bg); color:var(--ink);
       font-family:Georgia, serif; line-height:1.6; }
a { color:var(--accent); }
.book { background:var(--card); border-left:.5rem solid var(--accent); padding:.6rem 1rem; margin:.6rem 0; }
input, textarea, button { font:inherit; padding:.5rem; box-sizing:border-box; }
input:not([type=file]), textarea { width:100%; margin-bottom:.6rem; }
button { background:var(--accent); color:var(--on); border:0; cursor:pointer; }
.text { white-space:pre-wrap; background:var(--card); padding:1.2rem; font-size:1.1rem; }
nav { display:flex; justify-content:space-between; gap:1rem; }
</style></head><body>
<h1><a href="/">John's Reading Room</a></h1>
{% block body %}{% endblock %}
</body></html>"""

HOME = """{% extends layout %}{% block body %}
<form method="get"><input name="q" value="{{ q }}" placeholder="Search by title or author, then press Enter"></form>
{% for b in books %}
  <div class="book"><a href="{{ url_for('read', book_id=b.id) }}"><b>{{ b.title }}</b></a><br>{{ b.author }}</div>
{% else %}
  <p>No books found. Add one below.</p>
{% endfor %}
<h2>Add a book</h2>
{% if error %}<p role="alert"><b>{{ error }}</b></p>{% endif %}
<form method="post" action="{{ url_for('add') }}" enctype="multipart/form-data">
  <input name="title" placeholder="Title" required>
  <input name="author" placeholder="Author">
  <p>Upload a .txt or .pdf file: <input type="file" name="file" accept=".txt,.pdf"></p>
  <textarea name="text" rows="6" placeholder="Or type or paste the book here"></textarea>
  <button>Add book</button>
</form>
{% endblock %}"""

READ = """{% extends layout %}{% block body %}
<h2>{{ book.title }}</h2><p>{{ book.author }}</p>
{% if book.pdf %}
  <p><a href="{{ url_for('pdf', book_id=book.id) }}">Open the PDF</a></p>
{% else %}
  <div class="text">{{ content }}</div>
  <nav>
    <span>{% if page > 1 %}<a href="?page={{ page - 1 }}">Previous</a>{% endif %}</span>
    <span>Page {{ page }} of {{ total }}</span>
    <span>{% if page < total %}<a href="?page={{ page + 1 }}">Next</a>{% endif %}</span>
  </nav>
{% endif %}
<details><summary>Remove this book</summary>
  <form method="post" action="{{ url_for('delete', book_id=book.id) }}"><button>Delete permanently</button></form>
</details>
{% endblock %}"""


def render(template, **values):
    layout = app.jinja_env.from_string(LAYOUT)
    return render_template_string(template, layout=layout, **values)


def home_page(error=None):
    q = request.args.get("q", "")
    books = query(
        "SELECT id, title, author FROM books WHERE title LIKE ? OR author LIKE ? ORDER BY title",
        (f"%{q}%", f"%{q}%"))
    return render(HOME, books=books, q=q, error=error)


@app.get("/")
def home():
    return home_page()


@app.post("/add")
def add():
    title = request.form["title"].strip()
    author = request.form.get("author", "").strip()
    text = request.form.get("text", "").strip()
    pdf_data = None
    file = request.files.get("file")

    if file and file.filename:
        data = file.read()
        name = file.filename.lower()
        if name.endswith(".pdf") and data.startswith(b"%PDF"):
            pdf_data, text = data, ""
        elif name.endswith(".txt"):
            text = data.decode("utf-8-sig", errors="replace").strip()
        else:
            return home_page("Please upload a .txt or .pdf file.")

    if not title or not (text or pdf_data):
        return home_page("Add a title, plus a file or some text.")

    query("INSERT INTO books (title, author, text, pdf) VALUES (?, ?, ?, ?)",
          (title, author, text, pdf_data))
    return redirect(url_for("home"))


@app.get("/book/<int:book_id>")
def read(book_id):
    book = get_book(book_id)
    pages = paginate(book["text"] or "")
    # With no page in the address, reopen where you stopped.
    page = request.args.get("page", book["last_page"], type=int)
    page = max(1, min(page, len(pages)))
    query("UPDATE books SET last_page = ? WHERE id = ?", (page, book_id))
    return render(READ, book=book, content=pages[page - 1], page=page, total=len(pages))


@app.get("/pdf/<int:book_id>")
def pdf(book_id):
    book = get_book(book_id)
    if not book["pdf"]:
        abort(404)
    return send_file(io.BytesIO(book["pdf"]), mimetype="application/pdf")


@app.post("/delete/<int:book_id>")
def delete(book_id):
    query("DELETE FROM books WHERE id = ?", (book_id,))
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run()