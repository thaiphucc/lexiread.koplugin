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
    { path = "lexiread.koplugin/main.lua", mode = "file", index = 1 },
    { path = "lexiread.koplugin/_meta.lua", mode = "file", index = 2 },
    { path = "lexiread.koplugin/LICENSE", mode = "file", index = 3 },
    { path = "lexiread.koplugin/lexiread-hints.db", mode = "file", index = 4 },
    { path = "lexiread.koplugin/HINTS-LICENSE.md", mode = "file", index = 5 },
    { path = "lexiread.koplugin/lexiread/reference-licenses/OEWN-LICENSE.md", mode = "file", index = 6 },
    { path = "lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md", mode = "file", index = 7 },
    { path = "lexiread.koplugin/lexiread/store.lua", mode = "file", index = 8 },
    { path = "lexiread.koplugin/lexiread/overlay.lua", mode = "file", index = 9 },
    { path = "lexiread.koplugin/lexiread/library.lua", mode = "file", index = 10 },
    { path = "lexiread.koplugin/lexiread/hints.lua", mode = "file", index = 11 },
    { path = "lexiread.koplugin/lexiread/hint_quality.lua", mode = "file", index = 12 },
    { path = "lexiread.koplugin/lexiread/listchrome.lua", mode = "file", index = 13 },
    { path = "lexiread.koplugin/lexiread/listheader.lua", mode = "file", index = 14 },
    { path = "lexiread.koplugin/lexiread/richtext.lua", mode = "file", index = 15 },
    { path = "lexiread.koplugin/lexiread-word-labels.db", mode = "file", index = 16 },
    { path = "lexiread.koplugin/lexiread/word_labels.lua", mode = "file", index = 17 },
    { path = "lexiread.koplugin/lexiread/auto_hints.lua", mode = "file", index = 18 },
}
local manifest = assert(Package.inspect(reader(base), "0.4.0"))
assert(manifest.version.minor == 4 and #manifest.files == 18)
assert(not Package.inspect(reader(base), "0.6.1"), "Version mismatch must fail")
assert(not Package.inspect(reader({{ path = "../bad", mode = "file" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "other/main.lua", mode = "file" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "other/", mode = "directory" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "lexiread.koplugin/main.lua", mode = "symlink" }}), "0.6.1"))
assert(not Package.inspect(reader({{ path = "lexiread.koplugin/main.lua", mode = "file" },
    { path = "lexiread.koplugin/main.lua", mode = "file" }}), "0.6.1"))
local unexpected = {}
for _, e in ipairs(base) do unexpected[#unexpected + 1] = e end
unexpected[#unexpected + 1] = { path = "lexiread.koplugin/README.txt", mode = "file", index = 19 }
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
