"""Read wordfreq's pinned ``large_en`` cBpack into integer Zipf values.

The wordfreq wheel is a build-time input only.  ``load`` deliberately returns
all surface keys in the pack (including inflections); dictionary/POS filtering
belongs to the label builder.
"""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path
from zipfile import ZipFile

import msgpack

WHEEL_MEMBER = "wordfreq/data/large_en.msgpack.gz"
EXPECTED_HEADER = {"format": "cB", "version": 1}


def load(path: Path, expected_sha256: str | None = None) -> dict[str, int]:
    """Return ``{surface: zipf_x100}`` from a pinned wordfreq wheel.

    The first bucket after the cBpack header is index 0, so a word in bucket
    ``index`` has ``zipf_x100 = 900 - index``.  Unpacking the whole payload in
    one call avoids msgpack streaming's buffer-boundary behaviour.
    """
    path = Path(path)
    if expected_sha256 is not None:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected_sha256:
            raise ValueError(
                f"wordfreq wheel SHA-256 mismatch: expected {expected_sha256}, got {digest}"
            )

    with ZipFile(path) as wheel:
        packed = gzip.decompress(wheel.read(WHEEL_MEMBER))

    pack = msgpack.unpackb(packed, raw=False, use_list=True)
    if not isinstance(pack, list) or not pack:
        raise ValueError("wordfreq cBpack must be a non-empty list")
    header, *buckets = pack
    if (
        not isinstance(header, dict)
        or header != EXPECTED_HEADER
        or type(header.get("version")) is not int
    ):
        raise ValueError(f"unsupported wordfreq cBpack header: {header!r}")

    frequencies: dict[str, int] = {}
    for index, bucket in enumerate(buckets):
        if not isinstance(bucket, list):
            raise ValueError(f"wordfreq cBpack bucket {index} is not a list")
        zipf_x100 = 900 - index
        for word in bucket:
            if not isinstance(word, str):
                raise ValueError(f"wordfreq cBpack bucket {index} contains a non-string")
            frequencies[word] = zipf_x100
    return frequencies