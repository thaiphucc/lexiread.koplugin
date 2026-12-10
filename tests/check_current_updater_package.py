"""Exercise the current updater against a complete ZIP and one missing module."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_package_runtime_inventory import checked_entries, zip_entry_kind

COMPAT = "lexiread.koplugin/lexiread/compat.lua"

# The reader exposes entries from each actual ZIP. Each inspect call gets a
# fresh reader; expected entries never come from the updater's required list.
PROBE = r'''
package.preload["gettext"] = function() return function(s) return s end end
package.preload["lexiread/version"] = function() return dofile(arg[2]) end
local Package = dofile(arg[1])
local file = assert(io.open(arg[3], "rb"))
local meta = file:read("*a")
file:close()
local expected_version, scenario = arg[4], arg[5]
local entries = {}
for i = 6, #arg, 2 do
    entries[#entries + 1] = { path = arg[i], mode = arg[i + 1], index = i }
end
local function reader()
    local index = 0
    return {
        iterate = function()
            return function() index = index + 1; return entries[index] end
        end,
        extractToMemory = function(_, path)
            if path == "lexiread.koplugin/_meta.lua" then return meta end
        end,
    }
end
local manifest, reason = Package.inspect(reader(), expected_version)
if scenario == "complete" then
    assert(manifest, reason)
elseif scenario == "missing" then
    assert(not manifest and reason:find("required plugin file", 1, true),
        "Updater accepted a package missing compat.lua")
else
    error("Unknown ZIP fixture scenario: " .. scenario)
end
'''


def write_without_compat(source: Path, destination: Path) -> None:
    """Copy an actual ZIP while omitting exactly its one regular compat module."""
    if source.resolve() == destination.resolve():
        raise ValueError("Incomplete fixture must not overwrite the original ZIP")
    with zipfile.ZipFile(source) as original, source.open("rb") as stream:
        entries = checked_entries(original, stream)
        matches = [entry for entry in entries if entry.filename == COMPAT]
        if len(matches) != 1 or zip_entry_kind(matches[0]) != "file":
            raise ValueError("Complete ZIP must contain exactly one regular compat.lua")
        with zipfile.ZipFile(destination, "w") as incomplete:
            for entry in entries:
                if entry.filename != COMPAT:
                    incomplete.writestr(entry, original.read(entry))


def inspect_zip(archive_path: Path, temp: Path, scenario: str) -> bytes:
    with zipfile.ZipFile(archive_path) as bundle, archive_path.open("rb") as stream:
        entries = checked_entries(bundle, stream)
        meta = bundle.read("lexiread.koplugin/_meta.lua")
        version_match = re.search(rb"version\s*=\s*[\"']([^\"']+)[\"']", meta)
        if not version_match:
            raise ValueError("ZIP metadata has no plugin version")
        # The metadata holds the numeric base version even for prerelease tags.
        expected_version = version_match.group(1).decode("utf-8")
        names = [item for entry in entries
                 for item in (entry.filename, zip_entry_kind(entry))]
        meta_path = temp / f"{scenario}-meta.lua"
        meta_path.write_bytes(meta)
        subprocess.run([
            os.environ.get("LEXIREAD_LUA", "lua5.1"), str(temp / "probe.lua"),
            str(ROOT / "lexiread.koplugin/lexiread/update/package.lua"),
            str(ROOT / "lexiread.koplugin/lexiread/version.lua"),
            str(meta_path), expected_version, scenario, *names,
        ], check=True, stdin=subprocess.DEVNULL)
        return meta


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--write-without-compat", type=Path)
    args = parser.parse_args()
    if args.write_without_compat:
        write_without_compat(args.archive, args.write_without_compat)
        return
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        (temp / "probe.lua").write_text(PROBE, encoding="utf-8")
        incomplete = temp / "without-compat.zip"
        write_without_compat(args.archive, incomplete)
        complete_meta = inspect_zip(args.archive, temp, "complete")
        missing_meta = inspect_zip(incomplete, temp, "missing")
        if complete_meta != missing_meta:
            raise ValueError("Incomplete ZIP fixture changed the plugin metadata")
    print("Current updater accepts the complete ZIP and rejects missing compat.lua")


if __name__ == "__main__":
    main()
