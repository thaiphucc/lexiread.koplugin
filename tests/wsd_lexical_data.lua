local Phrases = require("lexiread/wsd_collocations")
local Data = require("lexiread/lesk_data")
local root = assert(arg[1], "pass repository path")
local ids, senses, phrases = {}, 0, 0
for _, choices in pairs(Data.entries) do
    for _, sense in ipairs(choices) do ids[sense.id] = true end
end
assert(Phrases.source_sha256 == "9ca6d1dcb75f822fdd66617f7d9da48142ace38dd544d6ad5e2feca1674ad3fe", "source hash")
for id, values in pairs(Phrases.entries) do
    assert(ids[id], "phrase refers to an unknown sense")
    senses = senses + 1
    assert(#values <= 8, "per-sense phrase cap")
    local seen = {}
    for _, phrase in ipairs(values) do
        assert(#phrase == 2 or #phrase == 3, "only bigrams and trigrams")
        local key = table.concat(phrase, "\0")
        assert(not seen[key], "duplicate phrase")
        seen[key] = true
        phrases = phrases + 1
    end
end
assert(senses == 119 and phrases == 664, "pinned source phrase count changed")
local size = 0
for _, name in ipairs({ "lesk_data.lua", "wsd_idf.lua", "wsd_collocations.lua", "wsd_idf_signatures.lua" }) do
    local file = assert(io.open(root .. "/lexiread.koplugin/lexiread/" .. name, "rb"))
    size = size + #file:read("*a")
    file:close()
end
assert(size <= 131072, "combined lexical data exceed 128 KiB")
print("WSD lexical data tests passed")