"""Tests for the build-time wordfreq cBpack reader."""

from __future__ import annotations

import gzip
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import msgpack

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.word_label_inputs.frequency import WHEEL_MEMBER, load

PINNED_WHEEL = (
    ROOT
    / ".lexiread-local"
    / "word-labels"
    / "sources"
    / "wordfreq-3.1.1-py3-none-any.whl"
)
EXPECTED_PINNED_VALUES = {
    "core": 473,
    "proof": 470,
    "emotional": 466,
    "formula": 445,
    "evolution": 441,
    "bang": 432,
    "briefly": 422,
    "pad": 401,
    "definitive": 380,
    "ubiquitous": 342,
    "insulated": 338,
    "conundrum": 300,
    "insulate": 283,
    "obstinate": 273,
    "refutation": 262,
    "definitives": 111,
}


def write_wheel(directory: Path, pack: object) -> Path:
    path = directory / "fixture.whl"
    payload = gzip.compress(msgpack.packb(pack, use_bin_type=True))
    with ZipFile(path, "w") as wheel:
        wheel.writestr(WHEEL_MEMBER, payload)
    return path


class FrequencyLoadTests(unittest.TestCase):
    def test_maps_buckets_from_header_and_preserves_surface_keys(self) -> None:
        pack = [
            {"format": "cB", "version": 1},
            ["core", "cores", "core's", "Running"],
            [],
            ["proof"],
            ["emotional"],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            values = load(write_wheel(Path(tmp), pack))

        self.assertEqual(
            values,
            {
                "core": 900,
                "cores": 900,
                "core's": 900,
                "Running": 900,
                "proof": 898,
                "emotional": 897,
            },
        )

    def test_rejects_wrong_format_or_version(self) -> None:
        for header in (
            {"format": "other", "version": 1},
            {"format": "cB", "version": 2},
            {"format": "cB", "version": True},
            {"format": "cB", "version": 1, "extra": True},
            ["cB", 1],
        ):
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                path = write_wheel(Path(tmp), [header, []])
                with self.assertRaisesRegex(ValueError, "header"):
                    load(path)

    def test_rejects_non_list_bucket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_wheel(Path(tmp), [{"format": "cB", "version": 1}, "core"])
            with self.assertRaisesRegex(ValueError, "bucket 0"):
                load(path)

    def test_optional_sha256_is_checked_before_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_wheel(Path(tmp), [{"format": "cB", "version": 1}, ["core"]])
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(load(path, expected_sha256=digest), {"core": 900})
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                load(path, expected_sha256="0" * 64)


@unittest.skipUnless(
    PINNED_WHEEL.is_file(),
    "private pinned wordfreq wheel absent; place it in .lexiread-local/word-labels/sources",
)
class PinnedWheelIntegrationTests(unittest.TestCase):
    def test_independently_observed_values(self) -> None:
        values = load(PINNED_WHEEL)
        self.assertEqual(
            {word: values.get(word) for word in EXPECTED_PINNED_VALUES},
            EXPECTED_PINNED_VALUES,
        )


if __name__ == "__main__":
    unittest.main()