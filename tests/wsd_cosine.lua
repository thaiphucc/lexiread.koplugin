local Cosine = require("lexiread/wsd/cosine")
local weights = { get = function() return 1 end }
local entry = { senses = {
    { id = "both", gloss = "both", signature = { "river", "shore" } },
    { id = "one", gloss = "one", signature = { "river" } },
} }
local result = Cosine.score({ status = "ready", counts = { river = 1, shore = 1 }, context_tokens = 2 }, entry, weights)
assert(math.abs(result.scores.both - 1) < 1e-10, result.scores.both)
assert(math.abs(result.scores.one - 1 / math.sqrt(2)) < 1e-10, result.scores.one)
local orthogonal = Cosine.score({ status = "ready", counts = { mountain = 1 }, context_tokens = 1 }, entry, weights)
assert(orthogonal.scores.both == 0 and orthogonal.scores.one == 0, "zero projected norm yields zero scores")
local scaled = Cosine.score({ status = "ready", counts = { river = 3, shore = 3 }, context_tokens = 2 }, entry, weights)
local unrelated = Cosine.score({ status = "ready", counts = { river = 1, mountain = 1 }, context_tokens = 2 }, entry, weights)
assert(math.abs(unrelated.scores.one - 1 / math.sqrt(2)) < 1e-10, "unrelated context must contribute to query norm")
local alternate_weights = { get = function(term) return term == "river" and 2 or 1 end }
local alternate = Cosine.score({ status = "ready", counts = { river = 1, shore = 1 }, context_tokens = 2 }, entry, alternate_weights)
assert(math.abs(alternate.scores.one - 0.8944271909999159) < 1e-10, "signature norm must follow the IDF source")
local original_again = Cosine.score({ status = "ready", counts = { river = 1, shore = 1 }, context_tokens = 2 }, entry, weights)
assert(math.abs(original_again.scores.one - 0.7071067811865475) < 1e-10, "different IDF sources must not share a norm")
local ordered = { alpha = 1, beta = 1, gamma = 1, river = 1 }
local reversed = {}
reversed.river, reversed.gamma, reversed.beta, reversed.alpha = 1, 1, 1, 1
local mixed_weights = { get = function(term) return term == "alpha" and 100000000 or 1 end }
local left = Cosine.score({ status = "ready", counts = ordered, context_tokens = 4 }, entry, mixed_weights)
local right = Cosine.score({ status = "ready", counts = reversed, context_tokens = 4 }, entry, mixed_weights)
assert(left.scores.one == right.scores.one, "query norm must not depend on insertion order")
assert(math.abs(scaled.scores.both - 1) < 1e-10, "uniform query scaling must not change cosine")
local Tokens = require("lexiread/wsd/tokens")
local Lesk = require("lexiread/lesk")
local accented = { senses = {
    { id = "whole", gloss = "whole", signature = { "naïve", "café", "O'Connor" } },
    { id = "fragment", gloss = "fragment", signature = { "na", "caf", "Connor" } },
} }
for _, quote in ipairs({ "'", "’" }) do
    local text = "bank naïve café O" .. quote .. "Connor" .. quote .. "s"
    local content = Tokens.content(Lesk.prepare(text, 1), "bank", {})
    local scored = Cosine.score(content, accented, weights)
    assert(math.abs(scored.scores.whole - 1) < 1e-10 and scored.scores.fragment == 0,
        "comparative scorer uses whole cues including the apostrophe cue")
end
print("WSD cosine tests passed")