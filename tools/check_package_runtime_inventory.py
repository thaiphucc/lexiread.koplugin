"""Check source, installed-updater requirements, and ZIP runtime files agree."""

import argparse
from collections import Counter
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "lexiread.koplugin"

# Read the actual Lua table through the same module that the updater uses.
# Hex encoding keeps paths unambiguous even if they contain whitespace.
READ_REQUIRED = r'''
local root = assert(os.getenv("LEXIREAD_INVENTORY_PLUGIN"))
package.path = root .. "/?.lua;" .. package.path
package.preload["gettext"] = function() return function(s) return s end end
local Package = dofile(root .. "/lexiread/update/package.lua")
for _, path in ipairs(Package.REQUIRED) do
    for i = 1, #path do io.write(string.format("%02x", path:byte(i))) end
    io.write("\n")
end
'''


def load_required(plugin: Path) -> list[str]:
    env = os.environ.copy()
    env["LEXIREAD_INVENTORY_PLUGIN"] = str(plugin)
    result = subprocess.run(
        [os.environ.get("LEXIREAD_LUA", "lua5.1"), "-e", READ_REQUIRED],
        check=True, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL,
    )
    return [bytes.fromhex(line).decode("utf-8") for line in result.stdout.splitlines()]


def zip_entry_kind(entry: zipfile.ZipInfo) -> str:
    """Match libarchive's ZIP creator-specific file type interpretation."""
    if entry.is_dir():
        return "directory"
    if entry.create_system == 0:
        return "directory" if entry.external_attr & 0x10 else "file"
    if entry.create_system == 3:
        mode = entry.external_attr >> 16
        kind = stat.S_IFMT(mode)
        if kind and not stat.S_ISREG(mode):
            return "directory" if stat.S_ISDIR(mode) else "unsupported"
    return "file"


def check_extra_fields(extra: bytes, path: str, location: str):
    offset = 0
    zip64 = None
    while offset < len(extra):
        if len(extra) - offset < 4:
            raise ValueError(f"malformed ZIP extra field in {location}: {path}")
        field, size = struct.unpack_from("<HH", extra, offset)
        offset += 4
        if offset + size > len(extra):
            raise ValueError(f"malformed ZIP extra field in {location}: {path}")
        if field == 0x6C78:
            raise ValueError(f"unsupported ZIP type override in {location}: {path}")
        if field == 0x7075:
            raise ValueError(f"unsupported ZIP filename override in {location}: {path}")
        if field == 0x0001:
            if zip64 is not None:
                raise ValueError(f"duplicate ZIP64 extra field in {location}: {path}")
            zip64 = memoryview(extra)[offset:offset + size]
        offset += size
    return zip64


def check_local_header(stream, entry: zipfile.ZipInfo) -> None:
    stream.seek(entry.header_offset)
    header = stream.read(30)
    if len(header) != 30:
        raise ValueError(f"truncated ZIP local header: {entry.filename}")
    signature, _, flags, method, _, _, crc, compressed, uncompressed, name_size, extra_size = struct.unpack(
        "<IHHHHHIIIHH", header
    )
    if signature != 0x04034B50:
        raise ValueError(f"invalid ZIP local header: {entry.filename}")
    if flags != entry.flag_bits:
        raise ValueError(f"ZIP local flags differ from central directory: {entry.filename}")
    if method != entry.compress_type:
        raise ValueError(f"ZIP local compression method differs from central directory: {entry.filename}")
    name = stream.read(name_size)
    if len(name) != name_size:
        raise ValueError(f"truncated ZIP local filename: {entry.filename}")
    decoded_name = name.decode("utf-8" if flags & 0x800 else "cp437")
    if decoded_name != entry.filename:
        raise ValueError(f"ZIP local filename differs from central directory: {entry.filename}")
    extra = stream.read(extra_size)
    if len(extra) != extra_size:
        raise ValueError(f"truncated ZIP local extra field: {entry.filename}")
    zip64 = check_extra_fields(extra, entry.filename, "local header")
    if zip64 is not None:
        offset = 0
        sizes = []
        for value in (uncompressed, compressed):
            if value == 0xFFFFFFFF:
                if len(zip64) - offset < 8:
                    raise ValueError(f"malformed ZIP64 local sizes: {entry.filename}")
                value = struct.unpack_from("<Q", zip64, offset)[0]
                if value > 0x7FFFFFFFFFFFFFFF:
                    raise ValueError(f"invalid ZIP64 local size: {entry.filename}")
                offset += 8
            sizes.append(value)
        uncompressed, compressed = sizes
    if crc != 0 and crc != entry.CRC:
        raise ValueError(f"ZIP local CRC differs from central directory: {entry.filename}")
    if compressed not in (0, 0xFFFFFFFF) and compressed != entry.compress_size:
        raise ValueError(f"ZIP local compressed size differs from central directory: {entry.filename}")
    if uncompressed not in (0, 0xFFFFFFFF) and uncompressed != entry.file_size:
        raise ValueError(f"ZIP local uncompressed size differs from central directory: {entry.filename}")


def checked_entries(archive: zipfile.ZipFile, stream) -> list[zipfile.ZipInfo]:
    """Reject ambiguous ZIP metadata before exposing entries to readers."""
    entries = archive.infolist()
    duplicates = sorted(name for name, count in Counter(e.filename for e in entries).items() if count > 1)
    if duplicates:
        raise ValueError(f"duplicate ZIP paths: {duplicates}")
    for entry in entries:
        check_extra_fields(entry.extra, entry.filename, "central directory")
        check_local_header(stream, entry)
    return entries


def check_inventory(plugin: Path, required: list[str], archive_path: Path) -> None:
    source_lua = {
        f"{plugin.name}/{path.relative_to(plugin).as_posix()}"
        for path in plugin.rglob("*.lua") if path.is_file()
    }
    required_lua = [path for path in required if path.endswith(".lua")]
    duplicates = sorted(path for path, count in Counter(required_lua).items() if count > 1)
    if duplicates:
        raise ValueError(f"duplicate required Lua paths: {duplicates}")

    with zipfile.ZipFile(archive_path) as archive, archive_path.open("rb") as stream:
        entries = checked_entries(archive, stream)
        archive_lua = set()
        for entry in entries:
            if not entry.filename.endswith(".lua"):
                continue
            if zip_entry_kind(entry) != "file":
                raise ValueError(f"non-regular Lua ZIP entry: {entry.filename}")
            archive_lua.add(entry.filename)

    manifest_lua = set(required_lua)
    if source_lua != manifest_lua or source_lua != archive_lua:
        raise ValueError(
            "runtime Lua inventories differ: "
            f"missing from required={sorted(source_lua - manifest_lua)}; "
            f"extra in required={sorted(manifest_lua - source_lua)}; "
            f"missing from ZIP={sorted(source_lua - archive_lua)}; "
            f"extra in ZIP={sorted(archive_lua - source_lua)}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        required = load_required(PLUGIN)
        check_inventory(PLUGIN, required, args.archive)
    except (OSError, subprocess.CalledProcessError, UnicodeError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Runtime inventory check failed: {exc}", file=sys.stderr)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(exc.stderr, file=sys.stderr, end="" if exc.stderr.endswith("\n") else "\n")
        return 1
    print("Source, required, and ZIP runtime Lua inventories match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
