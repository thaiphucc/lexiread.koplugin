local saved = {}
for name_index, name in ipairs({ "ffi/sha2", "lexiread/update/package" }) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end
local sha2 = require("ffi/sha2")
local Package = require("lexiread/update/package")

local meta = [[return { fullname = "LexiRead", version = "0.4.0" }]]
local function reader(entries, extra)
    local i = 0
    return setmetatable({
        iterate = function(self)
            return function()
                i = i + 1
                return entries[i]
            end
        end,
        extractToMemory = function(_, path)
            if path == "lexiread.koplugin/_meta.lua" then return meta end
            if extra and extra[path] then return extra[path] end
        end,
        extractToPath = function(_, index, path) if extra then extra.written = path end return true end,
    }, { __index = {
        iterate = function(self) return function() i = i + 1; return entries[i] end end,
    } })
end

local base = {
    { path = "lexiread.koplugin/", mode = "directory", index = 0 },
    { path = "lexiread.koplugin/lexiread/reference-licenses/OEWN-LICENSE.md", mode = "file", index = 1 },
}
local file_index = 2
for _, path in ipairs(Package.REQUIRED) do
    base[#base + 1] = { path = path, mode = "file", index = file_index }
    file_index = file_index + 1
end
local manifest = assert(Package.inspect(reader(base), "0.4.0"))
local manifest_paths = {}
for _, entry in ipairs(manifest.files) do manifest_paths[entry.path] = true end
local required_paths = {}
for _, required in ipairs(Package.REQUIRED) do
    required_paths[required] = true
    assert(manifest_paths[required], "Archive lost required module: " .. required)
end
for _, entry in ipairs(manifest.files) do
    assert(required_paths[entry.path] or entry.path == "lexiread.koplugin/lexiread/reference-licenses/OEWN-LICENSE.md",
        "Unexpected fixture entry: " .. entry.path)
end
local without_words = {}
for _, e in ipairs(base) do
    if e.path ~= "lexiread.koplugin/lexiread/words.lua" then without_words[#without_words + 1] = e end
end
local missing_words, missing_reason = Package.inspect(reader(without_words), "0.4.0")
assert(not missing_words and missing_reason:find("required plugin file", 1, true),
    "The updater must reject a package without words.lua")
assert(not Package.inspect(reader(base), "0.6.1"), "Version mismatch must fail")
assert(not Package.inspect(reader({{ path = "../bad", mode = "file" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "other/main.lua", mode = "file" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "other/", mode = "directory" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "lexiread.koplugin/main.lua", mode = "symlink" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "lexiread.koplugin/main.lua", mode = "file" },
    { path = "lexiread.koplugin/main.lua", mode = "file" }}), "0.6.1"))
local unexpected = {}
for _, e in ipairs(base) do unexpected[#unexpected + 1] = e end
unexpected[#unexpected + 1] = { path = "lexiread.koplugin/README.txt", mode = "file", index = 20 }
assert(not Package.inspect(reader(unexpected), "0.6.1"))

assert(Package.parse_checksum(string.rep("A", 64) .. "  lexiread.koplugin.zip") == string.rep("a", 64))
assert(Package.parse_checksum("bad") == nil)
local path = os.tmpname()
local file = assert(io.open(path, "wb")); file:write("hello"); file:close()
assert(Package.sha256_file(path, sha2) == sha2.sha256("hello"))
assert(Package.verify_checksum(path, sha2.sha256("hello"), sha2))
assert(not Package.verify_checksum(path, sha2.sha256("other"), sha2))
os.remove(path)

-- Real archive integration: build the actual plugin ZIP and exercise the same
-- Archiver reader and extraction path used by the updater.
local root = arg and arg[1] or "."
local release_tag = "v" .. dofile(root .. "/lexiread.koplugin/_meta.lua").version
local tmp = os.tmpname()
os.remove(tmp)
assert(os.execute("mkdir -p '" .. tmp .. "'") == 0)
assert(os.execute("cd '" .. root .. "' && python3 tools/package.py --tag " .. release_tag
    .. " --directory '" .. tmp .. "' >/dev/null") == 0)
local zip = tmp .. "/lexiread.koplugin.zip"
assert(os.execute("cd '" .. tmp .. "' && sha256sum lexiread.koplugin.zip > lexiread.koplugin.zip.sha256") == 0)
local Archiver = require("ffi/archiver")
local util = require("util")
local reader_ok, real_reader = pcall(Archiver.Reader.new, Archiver.Reader)
assert(reader_ok and real_reader:open(zip))
local real_manifest, real_err = Package.inspect(real_reader, release_tag)
assert(real_manifest, real_err)
real_reader:close()
-- Remove only compat.lua from a real copy of the built ZIP and inspect it
-- through the same Archiver reader used by the updater.
local incomplete_zip = tmp .. "/without-compat.zip"
assert(os.execute("python3 '" .. root .. "/tests/check_current_updater_package.py' '"
    .. zip .. "' --write-without-compat '" .. incomplete_zip .. "'") == 0)
local missing_reader = Archiver.Reader:new(); assert(missing_reader:open(incomplete_zip))
local missing_compat, compat_reason = Package.inspect(missing_reader, release_tag)
missing_reader:close()
assert(not missing_compat and compat_reason:find("required plugin file", 1, true),
    "The updater must reject a ZIP missing compat.lua")
local checksum_file = assert(io.open(tmp .. "/lexiread.koplugin.zip.sha256", "rb"))
local checksum_text = checksum_file:read("*a"); checksum_file:close()
local expected = Package.parse_checksum(checksum_text)
assert(expected, checksum_text)
assert(Package.verify_checksum(zip, expected, sha2))
local staging = tmp .. "/staging"
assert(util.makePath(staging))
local extract_reader = Archiver.Reader:new(); assert(extract_reader:open(zip))
local extracted, extract_err = Package.extract(extract_reader, real_manifest, staging, util.makePath)
extract_reader:close()
assert(extracted, extract_err)
for required_index, required in ipairs(Package.REQUIRED) do
    local relative = required:sub(#Package.ROOT + 2)
    local file = io.open(staging .. "/" .. relative, "rb")
    assert(file, "Missing extracted " .. relative)
    file:close()
end
os.execute("rm -rf '" .. tmp .. "'")

for name, module in pairs(saved) do package.loaded[name] = module end
print("Updater package tests passed")
