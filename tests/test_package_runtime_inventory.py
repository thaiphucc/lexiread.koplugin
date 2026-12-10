"""Regression cases for the packaged runtime inventory contract."""

import importlib.util
import os
from pathlib import Path
import stat
import runpy
import struct
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/check_package_runtime_inventory.py"
SPEC = importlib.util.spec_from_file_location("check_package_runtime_inventory", MODULE_PATH)
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)
PROBE_SPEC = importlib.util.spec_from_file_location(
    "check_current_updater_package",
    Path(__file__).resolve().parent / "check_current_updater_package.py",
)
probe = importlib.util.module_from_spec(PROBE_SPEC)
PROBE_SPEC.loader.exec_module(probe)


class RuntimeInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plugin = self.root / "lexiread.koplugin"
        (self.plugin / "lexiread").mkdir(parents=True)
        (self.plugin / "main.lua").write_text("return true\n", encoding="utf-8")
        (self.plugin / "lexiread/compat.lua").write_text("return true\n", encoding="utf-8")
        self.required = ["lexiread.koplugin/main.lua", "lexiread.koplugin/lexiread/compat.lua"]
        self.archive = self.root / "candidate.zip"

    def make_archive(self, names):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(self.archive, "w") as archive:
                for name in names:
                    archive.writestr(name, "fixture")

    def set_local_header_value(self, offset, value, fmt="<I"):
        with zipfile.ZipFile(self.archive) as archive:
            header_offset = archive.getinfo(self.required[1]).header_offset
        with self.archive.open("r+b") as stream:
            stream.seek(header_offset + offset)
            stream.write(struct.pack(fmt, value))

    def make_zip64_archive(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(self.required[0], "fixture")
            with archive.open(self.required[1], "w", force_zip64=True) as stream:
                stream.write(b"fixture")

    def make_archive_with_extra_override(self, override_id, payload, central_override, local_override):
        field_id = override_id if central_override else 0xCAFE
        entry = zipfile.ZipInfo(self.required[1])
        entry.create_system = 3
        entry.external_attr = (stat.S_IFREG | 0o644) << 16
        entry.extra = struct.pack("<HH", field_id, len(payload)) + payload
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(self.required[0], "fixture")
            archive.writestr(entry, "fixture")
        if local_override != central_override:
            with zipfile.ZipFile(self.archive) as archive:
                info = archive.infolist()[-1]
                offset = info.header_offset + 30 + len(self.required[1].encode("ascii"))
            with self.archive.open("r+b") as stream:
                stream.seek(offset)
                stream.write(struct.pack("<H", override_id if local_override else 0xCAFE))

    def test_matching_runtime_allows_extra_license_notices(self):
        self.make_archive(self.required + ["lexiread.koplugin/lexiread/reference-licenses/NOTICE.md"])
        inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_missing_compat_from_required_is_rejected_even_when_zip_has_it(self):
        self.make_archive(self.required)
        with self.assertRaisesRegex(ValueError, "missing from required=.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required[:1], self.archive)

    def test_missing_compat_from_zip_is_rejected_even_when_source_and_required_have_it(self):
        self.make_archive(self.required[:1])
        with self.assertRaisesRegex(ValueError, "missing from ZIP=.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_duplicate_zip_path_is_rejected_before_set_comparison(self):
        self.make_archive(self.required + [self.required[1]])
        with self.assertRaisesRegex(ValueError, "duplicate ZIP paths:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_extra_lua_in_zip_is_rejected(self):
        self.make_archive(self.required + ["lexiread.koplugin/extra.lua"])
        with self.assertRaisesRegex(ValueError, "extra in ZIP=.*extra.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_symlink_lua_in_zip_is_rejected(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(self.required[0], "fixture")
            link = zipfile.ZipInfo(self.required[1])
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, "target")
        with self.assertRaisesRegex(ValueError, "non-regular Lua ZIP entry:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_dos_directory_named_compat_lua_is_rejected(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(self.required[0], "fixture")
            directory = zipfile.ZipInfo(self.required[1])
            directory.create_system = 0
            directory.external_attr = 0x10
            archive.writestr(directory, "")
        with self.assertRaisesRegex(ValueError, "non-regular Lua ZIP entry:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_incomplete_fixture_removes_only_compat_from_the_real_zip(self):
        self.make_archive(self.required + ["lexiread.koplugin/LICENSE"])
        incomplete = self.root / "without-compat.zip"
        probe.write_without_compat(self.archive, incomplete)
        with zipfile.ZipFile(self.archive) as original, zipfile.ZipFile(incomplete) as result:
            self.assertEqual(
                result.namelist(),
                [name for name in original.namelist() if name != self.required[1]],
            )
            for entry in result.infolist():
                self.assertEqual(result.read(entry), original.read(entry.filename))
                self.assertEqual(entry.external_attr, original.getinfo(entry.filename).external_attr)

    def test_incomplete_fixture_cannot_overwrite_its_source(self):
        self.make_archive(self.required)
        with self.assertRaisesRegex(ValueError, "must not overwrite"):
            probe.write_without_compat(self.archive, self.archive)

    def test_central_extra_field_type_override_is_rejected(self):
        payload = struct.pack("<BI", 4, (stat.S_IFDIR | 0o755) << 16)
        self.make_archive_with_extra_override(0x6C78, payload, central_override=True, local_override=False)
        with self.assertRaisesRegex(ValueError, "type override in central directory:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_extra_field_type_override_is_rejected(self):
        payload = struct.pack("<BI", 4, (stat.S_IFDIR | 0o755) << 16)
        self.make_archive_with_extra_override(0x6C78, payload, central_override=False, local_override=True)
        with self.assertRaisesRegex(ValueError, "type override in local header:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_central_unicode_path_override_is_rejected(self):
        payload = struct.pack("<BI", 1, zlib.crc32(self.required[1].encode())) + b"other.lua"
        self.make_archive_with_extra_override(0x7075, payload, central_override=True, local_override=False)
        with self.assertRaisesRegex(ValueError, "filename override in central directory:"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_unicode_path_override_is_rejected(self):
        payload = struct.pack("<BI", 1, zlib.crc32(self.required[1].encode())) + b"other.lua"
        self.make_archive_with_extra_override(0x7075, payload, central_override=False, local_override=True)
        with self.assertRaisesRegex(ValueError, "filename override in local header:.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_fixture_writer_rejects_local_unicode_path_override(self):
        payload = struct.pack("<BI", 1, zlib.crc32(self.required[1].encode())) + b"other.lua"
        self.make_archive_with_extra_override(0x7075, payload, central_override=False, local_override=True)
        destination = self.root / "without-compat.zip"
        with self.assertRaisesRegex(ValueError, "filename override in local header:"):
            probe.write_without_compat(self.archive, destination)
        self.assertFalse(destination.exists())

    def test_current_updater_probe_rejects_central_unicode_path_override(self):
        payload = struct.pack("<BI", 1, zlib.crc32(self.required[1].encode())) + b"other.lua"
        self.make_archive_with_extra_override(0x7075, payload, central_override=True, local_override=False)
        with self.assertRaisesRegex(ValueError, "filename override in central directory:"):
            probe.inspect_zip(self.archive, self.root, "complete")

    def test_published_updater_probe_rejects_local_type_override(self):
        payload = struct.pack("<BI", 4, (stat.S_IFDIR | 0o755) << 16)
        self.make_archive_with_extra_override(0x6C78, payload, central_override=False, local_override=True)
        script = Path(__file__).resolve().parent / "release_updater_compat.py"
        published_commit = "93a32780208b09e27c78a729e5e12facc4ecee49"
        with patch.dict(os.environ, {"LEXIREAD_COMPAT_TAG": "v0.7.4"}), \
                patch("sys.argv", [str(script), str(self.archive)]), \
                patch("subprocess.check_output", side_effect=[published_commit + "\n", b"return {}"]), \
                self.assertRaisesRegex(ValueError, "type override in local header:"):
            runpy.run_path(str(script), run_name="__main__")

    def test_unrelated_zip_extra_field_is_allowed(self):
        self.make_archive_with_extra_override(0x7075, b"metadata", central_override=False, local_override=False)
        inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_filename_mismatch_is_rejected(self):
        self.make_archive(self.required)
        with zipfile.ZipFile(self.archive) as archive:
            offset = archive.getinfo(self.required[1]).header_offset + 30
        with self.archive.open("r+b") as stream:
            stream.seek(offset)
            stream.write(b"L")
        with self.assertRaisesRegex(ValueError, "local filename differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_crc_mismatch_is_rejected(self):
        self.make_archive(self.required)
        self.set_local_header_value(14, 1)
        with self.assertRaisesRegex(ValueError, "local CRC differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_compressed_size_mismatch_is_rejected(self):
        self.make_archive(self.required)
        self.set_local_header_value(18, 1)
        with self.assertRaisesRegex(ValueError, "local compressed size differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_uncompressed_size_mismatch_is_rejected(self):
        self.make_archive(self.required)
        self.set_local_header_value(22, 1)
        with self.assertRaisesRegex(ValueError, "local uncompressed size differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_compression_method_mismatch_is_rejected(self):
        self.make_archive(self.required)
        self.set_local_header_value(8, zipfile.ZIP_DEFLATED, "<H")
        with self.assertRaisesRegex(ValueError, "local compression method differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_local_flags_mismatch_is_rejected(self):
        self.make_archive(self.required)
        self.set_local_header_value(6, 8, "<H")
        with self.assertRaisesRegex(ValueError, "local flags differ.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_zero_local_crc_and_size_placeholders_are_allowed(self):
        self.make_archive(self.required)
        self.set_local_header_value(14, 0)
        self.set_local_header_value(18, 0)
        self.set_local_header_value(22, 0)
        inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_ffffffff_local_size_placeholders_are_allowed(self):
        self.make_archive(self.required)
        self.set_local_header_value(18, 0xFFFFFFFF)
        self.set_local_header_value(22, 0xFFFFFFFF)
        inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_matching_zip64_local_sizes_are_allowed(self):
        self.make_zip64_archive()
        inventory.check_inventory(self.plugin, self.required, self.archive)

    def test_zip64_local_size_mismatch_is_rejected(self):
        self.make_zip64_archive()
        extra_offset = 30 + len(self.required[1].encode("ascii"))
        self.set_local_header_value(extra_offset + 4, 1, "<Q")
        with self.assertRaisesRegex(ValueError, "local uncompressed size differs.*compat.lua"):
            inventory.check_inventory(self.plugin, self.required, self.archive)


if __name__ == "__main__":
    unittest.main()
