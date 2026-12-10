"""Fetch the verified English-English StarDict used by the Windows matrix.

The archive is not part of the plugin release. It is written under the
git-ignored .lexiread-local directory so tests can exercise a real dictionary
without bundling third-party data.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DICTIONARY = Path(".lexiread-local/dicts/en-en")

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


def common_git_directory() -> Path | None:
    marker = ROOT / ".git"
    if marker.is_dir():
        return marker
    if not marker.is_file():
        return None
    prefix, _, location = marker.read_text(encoding="utf-8").strip().partition(": ")
    if prefix != "gitdir" or not location:
        return None
    if os.name != "nt" and PureWindowsPath(location).is_absolute():
        try:
            location = subprocess.check_output(["wslpath", "-u", location], text=True).strip()
        except FileNotFoundError:
            return None  # A Windows checkout outside WSL cannot resolve this path.
    git_dir = ROOT / location
    common = git_dir / "commondir"
    if not common.is_file():
        return None
    return (git_dir / common.read_text(encoding="utf-8").strip()).resolve()


def dictionary_destination() -> Path:
    configured = os.environ.get("LEXIREAD_TEST_DICTIONARY")
    if configured:
        return Path(configured).expanduser().resolve()
    local = ROOT / LOCAL_DICTIONARY
    git_dir = common_git_directory()
    if git_dir is None or git_dir.name != ".git":
        return local
    shared = git_dir.parent / LOCAL_DICTIONARY
    if not (shared / "en-en/en-en.ifo").is_file() and (local / "en-en/en-en.ifo").is_file():
        return local  # Existing worktree-local installation.
    return shared


def check(destination: Path) -> bool:
    ifo = destination / "en-en/en-en.ifo"
    source_file = destination / ".source.json"
    if not ifo.is_file() or not source_file.is_file():
        print(f"Missing {ifo} or its source record. Run without --check to download it.", file=sys.stderr)
        return False
    try:
        recorded = json.loads(source_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"Cannot read {source_file}: {error}", file=sys.stderr)
        return False
    if recorded.get("sha256") != SHA256 or recorded.get("url") != URL:
        print(f"{source_file} does not describe the pinned dictionary.", file=sys.stderr)
        return False
    print(f"Verified source record and StarDict files in {destination}")
    return True


def fetch(destination: Path, force: bool) -> None:
    if not force and check(destination):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock = destination.with_name(f".{destination.name}.lock")
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise SystemExit(f"Dictionary install is locked at {lock}. Retry after the other fetch exits.") from error
    try:
        if destination.exists() and not force:
            if not check(destination):
                raise SystemExit(f"{destination} is incomplete. Use --force to replace it.")
            return
        install_dictionary(destination)
    finally:
        lock.rmdir()


def install_dictionary(destination: Path) -> None:
    previous = destination.with_name(f".{destination.name}.previous")
    if previous.exists() or previous.is_symlink():
        raise SystemExit(f"Found a prior dictionary backup at {previous}. Review it before retrying.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        archive = Path(temporary) / "en-en.zip"
        staged = Path(temporary) / "unpacked"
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
            if "en-en/en-en.ifo" not in names:
                raise SystemExit("Archive has no en-en.ifo")
            bundle.extractall(staged)
        (staged / ".source.json").write_text(json.dumps(SOURCE, indent=2) + "\n", encoding="utf-8")
        if destination.exists():
            destination.rename(previous)
        try:
            staged.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise
        if previous.is_symlink():
            previous.unlink()
        elif previous.exists():
            shutil.rmtree(previous)
    print(f"Installed en-en StarDict in {destination}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the pinned source record")
    parser.add_argument("--force", action="store_true", help="replace an existing download")
    parser.add_argument("--directory", action="store_true", help="print the resolved StarDict data directory")
    args = parser.parse_args()
    destination = dictionary_destination()
    if args.directory:
        print(destination / "en-en")
        return
    if args.check:
        raise SystemExit(0 if check(destination) else 1)
    fetch(destination, args.force)


if __name__ == "__main__":
    main()
