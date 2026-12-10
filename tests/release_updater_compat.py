"""Verify the candidate ZIP with independently pinned published updaters."""
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_package_runtime_inventory import checked_entries, zip_entry_kind

git = os.environ.get("LEXIREAD_GIT", "git")
archive = Path(sys.argv[1])
compat_tag = os.environ.get("LEXIREAD_COMPAT_TAG", "v0.7.3")
published_commits = {
    "v0.7.3": "0ccc074b15d01125dca82e0f065cb88297e1e35b",
    "v0.7.4": "93a32780208b09e27c78a729e5e12facc4ecee49",
}
if compat_tag not in published_commits:
    raise SystemExit(f"Unsupported published updater tag: {compat_tag}")
actual_commit = subprocess.check_output(
    [git, "rev-parse", f"{compat_tag}^{{}}"], text=True, stdin=subprocess.DEVNULL
).strip()
if actual_commit != published_commits[compat_tag]:
    raise SystemExit(f"{compat_tag} tag does not match the published updater")
source = subprocess.check_output(
    [git, "show", f"{compat_tag}:lexiread.koplugin/lexiread/update/package.lua"],
    stdin=subprocess.DEVNULL,
)
with zipfile.ZipFile(archive) as bundle, archive.open("rb") as stream:
    entries = checked_entries(bundle, stream)
    meta = bundle.read("lexiread.koplugin/_meta.lua")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "package.lua").write_bytes(source)
        (root / "version.lua").write_bytes(subprocess.check_output(
            [git, "show", f"{compat_tag}:lexiread.koplugin/lexiread/version.lua"],
            stdin=subprocess.DEVNULL,
        ))
        (root / "meta").write_bytes(meta)
        # File names are handed to Lua as individual arguments, without shell evaluation.
        script = root / "check.lua"
        script.write_text("""
package.preload["gettext"] = function() return function(s) return s end end
package.preload["lexiread/version"] = function() return dofile(arg[4]) end
local Package = dofile(arg[1])
local file = assert(io.open(arg[2], "rb"))
local meta = file:read("*a")
file:close()
local entries = {}
for i = 5, #arg, 2 do
    entries[#entries + 1] = { path = arg[i], mode = arg[i + 1], index = i }
end
local function reader()
    local index = 0
    return {
        iterate = function() return function() index = index + 1; return entries[index] end end,
        extractToMemory = function(_, path)
            if path == "lexiread.koplugin/_meta.lua" then return meta end
        end,
    }
end
local manifest, reason = Package.inspect(reader(), arg[3])
assert(manifest, reason)
for i, entry in ipairs(entries) do
    if entry.path == "lexiread.koplugin/lexiread/words.lua" then
        table.remove(entries, i)
        break
    end
end
local missing, missing_reason = Package.inspect(reader(), arg[3])
assert(not missing and missing_reason:find("required plugin file", 1, true),
    "Historical updater accepted an archive missing words.lua")
print("Pinned published updater accepts candidate and rejects a missing required file")
""", encoding="utf-8")
        def archive_entry(info):
            return info.filename, zip_entry_kind(info)

        indexed = [archive_entry(entry) for entry in entries]
        names = [item for entry in indexed for item in entry]
        import re
        version = re.search(rb'version\s*=\s*"([^"]+)"', meta).group(1).decode()
        subprocess.run(
            [os.environ.get("LEXIREAD_LUA", "lua5.1"), str(script), str(root / "package.lua"), str(root / "meta"), version, str(root / "version.lua"), *names],
            check=True, stdin=subprocess.DEVNULL,
        )
