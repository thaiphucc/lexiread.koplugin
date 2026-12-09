local AutoHints = require("lexiread/auto_hints")
local Hints = require("lexiread/hints")
local Metadata = require("lexiread/metadata")

local root = arg and arg[1] or "."
local path = root .. "/lexiread.koplugin/lexiread-metadata.db"
local balanced = { level = 3, specialized = 1 }
local broader = { level = 5, specialized = 1 }

local function classify(surface, settings)
    local row, canonical = Metadata.lookup(path, surface)
    local difficulty = Hints.difficulty(surface)
    if not difficulty and canonical and canonical ~= surface then
        difficulty = Hints.difficulty(canonical)
    end
    return AutoHints.classify({
        word = surface, difficulty = difficulty,
        w_level = row and row.w_level,
        s_level = row and row.s_level,
        communication = row and row.communication,
        awl = row and row.awl or 0,
        technical = row and row.technical or 0,
        subject = row and row.subject or 0,
        domain_all = row and row.domain_all or 0,
        style = row and row.style or 0,
        length = row and row.length or #surface,
    }, settings)
end

-- Reported false positives at Balanced: all are level 4-5 and must stay out.
for _, word in ipairs({ "bang", "evolution", "briefly", "definitives", "definitive",
    "proof", "formula", "emotional", "core" }) do
    assert(classify(word, balanced) == nil, word .. " must not be automatic at Balanced")
end

-- Reported misses: harder vocabulary must be eligible at Balanced.
for _, word in ipairs({ "refutation", "refute", "insulate", "insulated", "conundrum" }) do
    assert(classify(word, balanced), word .. " must be automatic at Balanced")
end

-- Broader support is an explicit choice, not a surprise.
assert(classify("bang", broader), "All levels includes everyday words")
assert(classify("emotional", broader), "All levels includes easier words")

-- Specialized terms are selectable as one category.
assert(classify("logarithm", { level = 2, specialized = 1 }))
assert(classify("logarithm", { level = 5, specialized = 3 }) == nil)

print("Automatic hint data tests passed")