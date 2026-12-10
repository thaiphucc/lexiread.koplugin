local Data = require("lexiread/lesk_data")
local root = assert(arg[1], "pass repository path")
local lemmas, senses, ids = 0, 0, {}
for _, choices in pairs(Data.entries) do
    lemmas = lemmas + 1
    assert(#choices >= 1 and #choices <= 4, "sense count exceeds cap")
    for _, sense in ipairs(choices) do
        senses = senses + 1
        assert(not ids[sense.id], "stable sense ID duplicated: " .. sense.id)
        ids[sense.id] = true
        assert(type(sense.gloss) == "string" and sense.gloss ~= "", "missing display gloss")
        assert(#sense.signature <= 24, "signature exceeds cap")
    end
end
assert(lemmas == 32 and senses == 119, "pilot inventory must be reused unchanged")
local file = assert(io.open(root .. "/lexiread.koplugin/lexiread/lesk_data.lua", "rb"))
local bytes = #file:read("*a")
file:close()
assert(bytes <= 131072, "sense data exceeds 128 KiB")
print("WSD inventory tests passed")