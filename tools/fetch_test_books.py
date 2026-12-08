"""Fetch public-domain EPUBs used by LexiRead's real-book checks.

The books stay in the git-ignored .lexiread-local directory and are never
included in the plugin ZIP. Project Gutenberg texts are public domain in the
United States; see each download's source page for its terms.
"""

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / ".lexiread-local" / "books"
BOOKS = {
    "alice.epub": {
        "title": "Alice's Adventures in Wonderland",
        "author": "Lewis Carroll",
        "url": "https://www.gutenberg.org/cache/epub/11/pg11-images.epub",
        "sha256": "d74d6896e5bd7507778ff22fa5503f6135cb431ef9413ce87eb1fe73060e59e2",
        "source": "https://www.gutenberg.org/ebooks/11",
    },
    "sherlock.epub": {
        "title": "The Adventures of Sherlock Holmes",
        "author": "Arthur Conan Doyle",
        "url": "https://www.gutenberg.org/cache/epub/1661/pg1661-images.epub",
        "sha256": "7ce96e074cf6ceecac49252b1c84956193839d89aded6912dfceac7d7973aad9",
        "source": "https://www.gutenberg.org/ebooks/1661",
    },
}


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def fetch(name: str, force: bool) -> None:
    meta = BOOKS[name]
    path = DESTINATION / name
    if path.is_file() and not force:
        if digest(path) == meta["sha256"]:
            print(f"Verified {path}")
            return
        raise SystemExit(f"{path} has the wrong hash; rerun with --force")
    DESTINATION.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(meta["url"], headers={"User-Agent": "LexiRead real-book test"})
    with urllib.request.urlopen(request, timeout=120) as response, path.open("wb") as target:
        target.write(response.read())
    actual = digest(path)
    if actual != meta["sha256"]:
        path.unlink()
        raise SystemExit(f"SHA256 mismatch for {path}: {actual}")
    print(f"Installed {path}")


def check() -> bool:
    ok = True
    for name, meta in BOOKS.items():
        path = DESTINATION / name
        if not path.is_file() or digest(path) != meta["sha256"]:
            print(f"Missing or unverified {path}", file=sys.stderr)
            ok = False
    if ok:
        print(f"Verified {len(BOOKS)} public-domain test books in {DESTINATION}")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the downloaded books")
    parser.add_argument("--force", action="store_true", help="replace existing downloads")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(0 if check() else 1)
    for name in BOOKS:
        fetch(name, args.force)


if __name__ == "__main__":
    main()
