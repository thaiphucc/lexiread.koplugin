local AutoHints = require("lexiread/auto_hints")
local Hints = require("lexiread/hints")
local WordLabels = require("lexiread/word_labels")

local root = assert(arg[1], "pass the repository root")
local labels = assert(WordLabels.open(root .. "/lexiread.koplugin"),
    "The bundled word-label database must be readable")

local function row(word)
    local record = labels:lookup(word)
    if record then
        record.word = word
        return record
    end
end

for _, word in ipairs({ "conundrum", "insulate", "insulated", "obstinate", "refutation" }) do
    local value = assert(row(word), "Missing label for " .. word)
    assert(AutoHints.classify(value, { min_band = 5, include_specialist = 1 }),
        word .. " must be eligible at Advanced")
    assert(Hints.lookup(word) or Hints.lookup(value.canonical),
        word .. " must have a short definition")
end

local easier = assert(row("paparazzi"))
assert(easier.canonical == "paparazzo" and easier.band == 3,
    "Alias must expose its own surface band")
assert(not AutoHints.classify(easier, { min_band = 5, include_specialist = 1 }),
    "An easier alias must be filtered at Advanced despite a harder canonical entry")

local harder = assert(row("angles"))
assert(harder.canonical == "angle" and harder.band == 5,
    "Alias must expose its own harder surface band")
assert(AutoHints.classify(harder, { min_band = 5, include_specialist = 1 }),
    "A difficult alias must remain eligible despite an easier canonical entry")

for _, word in ipairs({ "bang", "evolution", "briefly", "proof", "formula", "emotional", "core" }) do
    local value = assert(row(word), "Missing label for " .. word)
    assert(not AutoHints.classify(value, { min_band = 5, include_specialist = 1 }),
        word .. " must be below Advanced")
end

local ubiquitous = assert(row("ubiquitous"))
assert(AutoHints.classify(ubiquitous, { min_band = 5, include_specialist = 1 }),
    "The native flow uses ubiquitous at min 4 only to stay independent of the cutoff")
assert(Hints.lookup("ubiquitous") or Hints.lookup(ubiquitous.canonical))
assert(labels:lookup("insulated").canonical == "insulate", "Alias must resolve to its OEWN lemma")
assert(Hints.lookup("insulate") == "cover to block heat or sound",
    "The canonical gloss must back the alias manual-hint path")
assert(labels:lookup("definitives") == nil, "Ambiguous aliases must not be written")
labels:close()

print("Automatic hint data tests passed")