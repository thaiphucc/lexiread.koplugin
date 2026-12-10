"""Verify the candidate ZIP with the updater shipped in v0.7.3."""
import os
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

git = os.environ.get("LEXIREAD_GIT", "git")
archive = Path(sys.argv[1])
expected_commit = "0ccc074b15d01125dca82e0f065cb88297e1e35b"
actual_commit = subprocess.check_output(
    [git, "rev-parse", "v0.7.3^{}"], text=True
).strip()
if actual_commit != expected_commit:
    raise SystemExit("v0.7.3 tag does not match the published updater")
source = subprocess.check_output(
    [git, "show", "v0.7.3:lexiread.koplugin/lexiread/update/package.lua"],
)
with zipfile.ZipFile(archive) as bundle:
    entries = bundle.infolist()
    meta = bundle.read("lexiread.koplugin/_meta.lua")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "package.lua").write_bytes(source)
        (root / "version.lua").write_bytes(subprocess.check_output(
            [git, "show", "v0.7.3:lexiread.koplugin/lexiread/version.lua"],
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
print("v0.7.3 updater accepts candidate and rejects a missing required file")
""", encoding="utf-8")
        def archive_entry(info):
            mode = info.external_attr >> 16
            kind = "directory" if info.is_dir() else "file"
            if mode and stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                kind = "unsupported"
            return info.filename, kind

        indexed = [archive_entry(entry) for entry in entries]
        names = [item for entry in indexed for item in entry]
        import re
        version = re.search(rb'version\s*=\s*"([^"]+)"', meta).group(1).decode()
        subprocess.run(
            [os.environ.get("LEXIREAD_LUA", "lua5.1"), str(script), str(root / "package.lua"), str(root / "meta"), version, str(root / "version.lua"), *names],
            check=True,
        )
