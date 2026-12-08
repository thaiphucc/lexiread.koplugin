"""Fetch the verified English-English StarDict used by the Windows matrix.

The archive is not part of the plugin release. It is written under the
git-ignored .lexiread-local directory so tests can exercise a real dictionary
without bundling third-party data.
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / ".lexiread-local" / "dicts" / "en-en"
SOURCE_FILE = DESTINATION / ".source.json"
IFO = DESTINATION / "en-en" / "en-en.ifo"

RELEASE = "v1.3.0"
URL = f"https://github.com/DanielGregorini/koreader-dicts/releases/download/{RELEASE}/en-en.zip"
SHA256 = "142327769b0f4e2cd0e442a826bc6e561e5246a7796934ff23618c1c6984ab3c"
SIZE = 91941511
SOURCE = {
    "release": RELEASE,
    "url": URL,
    "sha256": SHA256,
    "size": SIZE,
    "license": "CC-BY-SA-4.0",
    "sources": ["pwn30 (Princeton WordNet 3.0)", "wikt-en-def (English Wiktionary via kaikki.org)"],
}


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def check() -> bool:
    if not IFO.is_file() or not SOURCE_FILE.is_file():
        print(f"Missing {IFO}; run without --check to download it.", file=sys.stderr)
        return False
    try:
        recorded = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"Cannot read {SOURCE_FILE}: {error}", file=sys.stderr)
        return False
    if recorded.get("sha256") != SHA256 or recorded.get("url") != URL:
        print(f"{SOURCE_FILE} does not describe the pinned dictionary.", file=sys.stderr)
        return False
    print(f"Verified source record and StarDict files in {DESTINATION}")
    return True


def fetch(force: bool) -> None:
    if check() and not force:
        return
    if DESTINATION.exists():
        if not force:
            raise SystemExit(f"{DESTINATION} exists but is incomplete; use --force to replace it")
        shutil.rmtree(DESTINATION)
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DESTINATION.parent) as temporary:
        archive = Path(temporary) / "en-en.zip"
        request = urllib.request.Request(URL, headers={"User-Agent": "LexiRead dictionary fetch"})
        with urllib.request.urlopen(request, timeout=120) as response, archive.open("wb") as target:
            shutil.copyfileobj(response, target)
        size = archive.stat().st_size
        if size != SIZE:
            raise SystemExit(f"Downloaded {size} bytes, expected {SIZE}")
        actual = digest(archive)
        if actual != SHA256:
            raise SystemExit(f"SHA256 mismatch: {actual}")
        with zipfile.ZipFile(archive) as bundle:
            names = bundle.namelist()
            if not names or any(
                not name.startswith("en-en/") or Path(name).is_absolute() or ".." in Path(name).parts
                for name in names
            ):
                raise SystemExit("Archive layout is not the expected en-en/ directory")
            bundle.extractall(DESTINATION)
    SOURCE_FILE.write_text(json.dumps(SOURCE, indent=2) + "\n", encoding="utf-8")
    print(f"Installed en-en StarDict in {DESTINATION}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the pinned source record")
    parser.add_argument("--force", action="store_true", help="replace an existing download")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(0 if check() else 1)
    fetch(args.force)


if __name__ == "__main__":
    main()
