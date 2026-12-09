local AutoHints = require("lexiread/auto_hints")
local Hints = require("lexiread/hints")
local Metadata = require("lexiread/metadata")

local root = assert(arg[1], "pass the repository root")
local path = Metadata.path(root .. "/lexiread.koplugin")
assert(Metadata.load(path), "The bundled Longman metadata must be readable")

-- Verify the policy against actual dictionary entries, including glosses
-- that exist when a matching Longman level does not.
for _, word in ipairs({ "adrenaline", "counterintuitive", "conundrum", "insulate" }) do
    assert(Hints.lookup(word), word .. " must have a short definition")
    assert(not AutoHints.classify(Metadata.lookup(path, word), { mode = 3 }),
        word .. " must require a lookup or a manual hint request")
end

for _, word in ipairs({ "biscuit", "opportunity", "however", "emotional" }) do
    local row = assert(Metadata.lookup(path, word))
    assert(not AutoHints.classify(row, { mode = 3 }), word .. " is too common for automatic hints")
end

for _, word in ipairs({ "ubiquitous", "deduction", "deductions" }) do
    local row, canonical = Metadata.lookup(path, word)
    assert(Hints.lookup(word) or Hints.lookup(canonical), word .. " must have a hint")
    assert(AutoHints.classify(row, { mode = 2 }), word .. " should be eligible at Balanced")
end

print("Automatic hint data tests passed")
