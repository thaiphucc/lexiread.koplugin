"""Generate two synthetic EPUBs and an original StarDict fixture."""

import argparse
import gzip
import struct
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


def book(path: Path, title: str, pages: list[str]) -> None:
    names = [f"chapter-{index}.xhtml" for index in range(len(pages))]
    manifest = "".join(
        f'<item id="ch{i}" href="{name}" media-type="application/xhtml+xml"/>'
        for i, name in enumerate(names)
    )
    spine = "".join(f'<itemref idref="ch{i}"/>' for i in range(len(pages)))
    nav = "".join(
        f'<li><a href="{name}">Chapter {i + 1}</a></li>' for i, name in enumerate(names)
    )
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as epub:
        epub.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        epub.writestr(
            "META-INF/container.xml",
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        epub.writestr(
            "book.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="id">urn:lexiread:{path.stem}</dc:identifier>'
            f"<dc:title>{escape(title)}</dc:title><dc:language>en</dc:language>"
            '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
            '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
            f'properties="nav"/>{manifest}</manifest><spine>{spine}</spine></package>',
        )
        epub.writestr(
            "nav.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            f'<head><title>Contents</title></head><body><nav epub:type="toc"><ol>{nav}</ol></nav></body></html>',
        )
        for i, (name, paragraph) in enumerate(zip(names, pages, strict=True)):
            epub.writestr(name, (
                '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>'
                f"Chapter {i + 1}</title></head><body><h1>{escape(title)}</h1>"
                f'<p style="line-height: 2; margin-bottom: 2em;">{escape(paragraph)}</p></body></html>'
            ))


def dictionary(directory: Path, name: str, entries: dict[str, str], kind: str = "m") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    definitions, index = bytearray(), bytearray()
    for word, definition in sorted(entries.items()):
        payload = definition.encode()
        index += word.encode() + b"\0" + struct.pack(">II", len(definitions), len(payload))
        definitions += payload
    prefix = directory / "lexiread-fixture"
    prefix.with_suffix(".dict").write_bytes(definitions)
    prefix.with_suffix(".idx").write_bytes(index)
    prefix.with_suffix(".ifo").write_text(
        f"StarDict's dict ifo file\nversion=2.4.2\nbookname={name}\n"
        f"wordcount={len(entries)}\nidxfilesize={len(index)}\nsametypesequence={kind}\nlang=en-en\n",
        encoding="utf-8",
    )


def dictd_sample(directory: Path, basename: str, words: set[str]) -> dict[str, str]:
    """Read offsets from the packaged local DICT index and retain the requested entries."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"

    def number(encoded: str) -> int:
        result = 0
        for digit in encoded:
            result = (result << 6) | alphabet.index(digit)
        return result

    content = gzip.decompress((directory / f"{basename}.dict.dz").read_bytes())
    entries: dict[str, str] = {}
    for line in (directory / f"{basename}.index").read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if len(fields) < 3:
            continue
        word, offset, length = fields[:3]
        word = word.casefold()
        if word in words and word not in entries:
            start = number(offset)
            entries[word] = content[start : start + number(length)].decode("utf-8")
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--dictd-directory", type=Path, help="include local GNU GCIDE and WordNet samples")
    parser.add_argument("--words", type=Path, help="extra words to sample from the local dictd data")
    args = parser.parse_args()
    root = args.destination
    root.mkdir(parents=True, exist_ok=True)
    book(root / "first.epub", "LexiRead Test One", [
        "The committee faced a conundrum. It wrote a letter asking for help.",
        "The travellers encountered another conundrum. They asked everyone they met.",
    ])
    book(root / "second.epub", "LexiRead Test Two", [
        "Another reader understood the conundrum immediately. Maps were ubiquitous in the room.",
        "A new conundrum appeared the next morning. The clerk was ostensibly prepared.",
    ])
    wordlist = {
        "conundrum": "A difficult problem.",
        "ostensibly": "Apparently true or intended.",
        "ubiquitous": "Present almost everywhere.",
    }
    dictionary(root / "dictionary", "LexiRead Test English", wordlist)
    dictionary(root / "dictionary-html", "LexiRead Test HTML", {
        word: f'<div class="headword">{word}</div><p class="definition">{definition}</p>'
        f'<p class="definition">A second sense for {word}.</p>'
        for word, definition in wordlist.items()
    }, "h")
    if args.dictd_directory:
        sample = set(wordlist) | {"bank", "light", "read", "word", "review", "set", "set up", "figure out"}
        if args.words:
            sample |= {
                line.strip().casefold() for line in args.words.read_text(encoding="utf-8").splitlines()
                if line.strip()
            }
        for basename, title in (("gcide", "GNU GCIDE Test"), ("wn", "Princeton WordNet Test")):
            entries = dictd_sample(args.dictd_directory, basename, sample)
            if not entries:
                raise ValueError(f"No requested entries in {basename}")
            dictionary(root / f"dictionary-{basename}", title, entries)
            print(f"{title}: {len(entries)} sample entries")


if __name__ == "__main__":
    main()
