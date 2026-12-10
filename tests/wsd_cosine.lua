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
assert(math.abs(scaled.scores.both - 1) < 1e-10, "uniform query scaling must not change cosine")
print("WSD cosine tests passed")