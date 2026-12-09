"""Extract fixed real-book word lists from the downloaded public-domain EPUBs."""

import argparse
import html
import re
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BOOKS = ROOT / ".lexiread-local" / "books"

BOOK_WORDS = {
    "alice.epub": [
        "curious", "rabbit", "hurried", "beautiful", "conversation",
        "beginning", "strange", "garden", "creature", "distance",
    ],
    "sherlock.epub": [
        "evidence", "observation", "remarkable", "suspicious", "investigation",
        "singular", "convinced", "impression", "mystery", "solution",
    ],
}
INFLECTED = ["wondered", "looking", "seemed", "talking", "thinking", "started", "asking", "hurried", "beginning"]


def epub_text(path: Path) -> str:
    with ZipFile(path) as archive:
        parts = []
        for name in archive.namelist():
            if not name.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            data = archive.read(name).decode("utf-8", "replace")
            data = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", data, flags=re.I | re.S)
            data = re.sub(r"<[^>]+>", " ", data)
            parts.append(html.unescape(data))
    return re.sub(r"\s+", " ", " ".join(parts)).casefold()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", type=Path, nargs="?", default=DEFAULT_BOOKS)
    args = parser.parse_args()
    words, inflected, rows = [], [], []
    texts = {}
    for name, selected in BOOK_WORDS.items():
        path = args.books / name
        if not path.is_file():
            raise SystemExit(f"Missing {path}; run python tools/fetch_test_books.py")
        text = texts[name] = epub_text(path)
        for word in selected:
            if not re.search(rf"\b{re.escape(word)}\b", text):
                raise SystemExit(f"{word!r} does not occur in {name}; update the book word list")
            if word not in words:
                words.append(word)
            rows.append(f"{name}\t{word}")
    for word in INFLECTED:
        if any(re.search(rf"\b{re.escape(word)}\b", text) for text in texts.values()):
            inflected.append(word)
    if len(inflected) < 6:
        raise SystemExit("Not enough inflected forms found in the real books")

    words_path = args.books / "real_words.txt"
    inflected_path = args.books / "real_inflected.txt"
    matrix_path = args.books / "real_words.tsv"
    words_path.write_text("\n".join(words) + "\n", encoding="utf-8")
    inflected_path.write_text("\n".join(inflected) + "\n", encoding="utf-8")
    matrix_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"Real books: {len(words)} words, {len(inflected)} inflected forms, {len(rows)} book-word pairs")


if __name__ == "__main__":
    main()
