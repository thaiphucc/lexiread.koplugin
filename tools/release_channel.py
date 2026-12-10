"""Classify release tags and create explicitly requested release drafts."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METADATA = ROOT / "lexiread.koplugin" / "_meta.lua"
VERSION_RE = re.compile(r'version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"')
TAG_RE = re.compile(
    r"v(?P<base>[0-9]+\.[0-9]+\.[0-9]+)(?:-(?P<suffix>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


def classify_tag(tag: str, metadata: str) -> dict:
    """Return the release channel for *tag* using _meta.lua *metadata*."""
    version = VERSION_RE.search(metadata)
    if version is None:
        raise ValueError(
            "lexiread.koplugin/_meta.lua must contain a numeric "
            'version = "X.Y.Z"'
        )

    match = TAG_RE.fullmatch(tag)
    if match is None:
        raise ValueError(
            "release tag must be vX.Y.Z or vX.Y.Z-<prerelease> using only "
            "letters, digits, hyphens, and dots in a nonempty suffix"
        )

    base_version = version.group(1)
    if match.group("base") != base_version:
        raise ValueError(
            f"release tag {tag!r} does not match lexiread.koplugin/_meta.lua "
            f"version {base_version!r}"
        )

    prerelease = match.group("suffix") is not None
    return {
        "tag": tag,
        "base_version": base_version,
        "prerelease": prerelease,
        "latest": not prerelease,
    }


def main(argv=None, *, run=subprocess.run):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--draft", action="store_true")
    args = parser.parse_args(argv)

    channel = classify_tag(args.tag, METADATA.read_text(encoding="utf-8"))
    if not args.draft:
        print(json.dumps(channel))
        return

    command = [
        "gh", "release", "create", args.tag,
        "--verify-tag", "--draft", "--generate-notes",
    ]
    if channel["prerelease"]:
        command.append("--prerelease")
    command.append(f"--latest={'true' if channel['latest'] else 'false'}")
    command.extend([
        "dist/lexiread.koplugin.zip",
        "dist/lexiread.koplugin.zip.sha256",
    ])
    run(command, check=True)


if __name__ == "__main__":
    main()
