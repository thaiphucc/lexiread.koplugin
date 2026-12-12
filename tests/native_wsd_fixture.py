#!/usr/bin/env python3
"""Generate a native WSD fixture containing 16 automatic-hint candidates.

The fixture uses bundled label and hint data without changing selection code.
Actual rendered hint counts and layout must be observed in KOReader.
"""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

SCHEMA = "lexiread-wsd-native-render-fixture-v2"
BOOK = "native-hints"
EPUB_NAME = f"{BOOK}.epub"
MANIFEST_NAME = "manifest.json"
TARGET = "acumen"
NEIGHBOR = "afire"
PAIRS = (
    ("acumen", "afire"),
    ("adamant", "aglow"),
    ("abjure", "afar"),
    ("abate", "afield"),
    ("agate", "afloat"),
    ("agave", "afoul"),
    ("abject", "agog"),
    ("aflame", "afresh"),
)
WORDS = tuple(word for pair in PAIRS for word in pair)
FILLER = "i"
FILLERS_PER_LINE = 7
CAP = 12
MIN_BASELINE = 13
MAX_HINT_BYTES = 160
FONT_SIZE = 24
LINE_SPACING = 150
VIEWPORT = "430x620"
AUTO_MIN_BAND = 5
LINE_DENSITY = 2
CANDIDATE = "an overlong replacement gloss that cannot be placed " * 3


def fixture_lines():
    return [
        " ".join((left, *([FILLER] * FILLERS_PER_LINE), right)) + "."
        for left, right in PAIRS
    ]


def _source_rows(repo_root):
    labels_uri = (repo_root / "lexiread.koplugin/lexiread-word-labels.db").resolve().as_uri()
    hints_uri = (repo_root / "lexiread.koplugin/lexiread-hints.db").resolve().as_uri()
    with closing(sqlite3.connect(labels_uri + "?mode=ro", uri=True)) as labels, \
            closing(sqlite3.connect(hints_uri + "?mode=ro", uri=True)) as hints:
        rows = {}
        for word in WORDS:
            label = labels.execute(
                "SELECT band, specialist FROM entries WHERE word = ? COLLATE NOCASE",
                (word,),
            ).fetchone()
            hint = hints.execute(
                "SELECT short_def FROM entries WHERE word = ? COLLATE NOCASE",
                (word,),
            ).fetchone()
            if label is None:
                raise ValueError(f"fixture word has no production label row: {word}")
            if hint is None or not hint[0]:
                raise ValueError(f"fixture word has no production hint: {word}")
            band, specialist = int(label[0]), int(label[1])
            if band < AUTO_MIN_BAND:
                raise ValueError(f"fixture word is below the automatic band: {word}")
            if len(hint[0].encode("utf-8")) > MAX_HINT_BYTES:
                raise ValueError(f"fixture hint exceeds the production byte gate: {word}")
            rows[word] = {
                "band": band,
                "specialist": specialist,
                "hint": hint[0],
            }
        filler = labels.execute(
            "SELECT band FROM entries WHERE word = ? COLLATE NOCASE", (FILLER,)
        ).fetchone()
        if filler is None or int(filler[0]) >= AUTO_MIN_BAND:
            raise ValueError("filler must be present and below the automatic hint band")
        return rows


def _write_epub(path):
    lines = fixture_lines()
    title = "WSD native hint fixture"
    paragraphs = "".join(f"<p>{escape(line)}</p>" for line in lines)
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as epub:
        epub.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        epub.writestr(
            "META-INF/container.xml",
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="book.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        epub.writestr(
            "book.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="id">urn:lexiread:{BOOK}</dc:identifier>'
            f"<dc:title>{escape(title)}</dc:title><dc:language>en</dc:language>"
            '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
            '<manifest><item id="nav" href="nav.xhtml" '
            'media-type="application/xhtml+xml" properties="nav"/>'
            '<item id="ch1" href="chapter-1.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest><spine><itemref idref="ch1"/></spine></package>',
        )
        epub.writestr(
            "nav.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.w3.org/2007/ops"><head><title>Contents</title>'
            '</head><body><nav epub:type="toc"><ol>'
            '<li><a href="chapter-1.xhtml">Chapter 1</a></li></ol></nav></body></html>',
        )
        epub.writestr(
            "chapter-1.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
            f"<title>{escape(title)}</title>"
            "<style>html,body{margin:0;padding:0;}p{margin:0;line-height:2.5;}</style>"
            f"</head><body>{paragraphs}</body></html>",
        )


def generate(destination, repo_root=None):
    """Create the fixture in a new directory and return its manifest."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"refusing to reuse fixture directory: {destination}")
    repo_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[1]
    rows = _source_rows(repo_root)
    target_hint = rows[TARGET]["hint"]
    if len(CANDIDATE.encode("utf-8")) > MAX_HINT_BYTES:
        raise ValueError("candidate must pass the production byte gate")
    if len(CANDIDATE.encode("utf-8")) <= len(target_hint.encode("utf-8")):
        raise ValueError("candidate must be longer than the target baseline hint")
    destination.mkdir(parents=True)
    _write_epub(destination / EPUB_NAME)
    manifest = {
        "schema": SCHEMA,
        "book": BOOK,
        "epub": EPUB_NAME,
        "target": TARGET,
        "neighbor": NEIGHBOR,
        "candidate": CANDIDATE,
        "candidate_bytes": len(CANDIDATE.encode("utf-8")),
        "target_baseline_hint": target_hint,
        "cap": CAP,
        "minimum_baseline": MIN_BASELINE,
        "expected_words": list(WORDS),
        "pairs": [list(pair) for pair in PAIRS],
        "filler": FILLER,
        "fillers_per_line": FILLERS_PER_LINE,
        "layout": {
            "font_size": FONT_SIZE,
            "line_spacing": LINE_SPACING,
            "viewport": VIEWPORT,
            "auto_min_band": AUTO_MIN_BAND,
            "line_density": LINE_DENSITY,
        },
        "source_rows": rows,
    }
    (destination / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new fixture directory")
    args = parser.parse_args()
    manifest = generate(args.destination)
    print(
        f"WSD NATIVE RENDER FIXTURE words={len(manifest['expected_words'])} "
        f"target={manifest['target']} neighbor={manifest['neighbor']} "
        f"candidate_bytes={manifest['candidate_bytes']}"
    )


if __name__ == "__main__":
    main()
