local BM25 = require("lexiread/wsd/bm25")
local weights = { get = function() return 1 end }
local content = { status = "ready", counts = { river = 2 }, context_tokens = 1 }
local entry = { senses = {
    { id = "short", gloss = "short", signature = { "river" } },
    { id = "average", gloss = "average", signature = { "river", "shore" } },
} }
local result = BM25.score(content, entry, { idf = weights, average_length = 2 }, {})
-- k1=1.5, b=.75, query frequency=2, document frequency=1: short=2.580645..., average=2.
assert(math.abs(result.scores.short - 2.58064516129) < 1e-8, result.scores.short)
assert(math.abs(result.scores.average - 2) < 1e-8, result.scores.average)
assert(result.ranking[1].sense_id == "short", "shorter signature has stronger normalized match")
local empty = BM25.score(content, entry, { idf = weights, average_length = 0 }, {})
assert(empty.status == "no_senses", "zero average length fails closed")
local no_overlap = BM25.score({ status = "ready", counts = { ocean = 1 }, context_tokens = 1 },
    entry, { idf = weights, average_length = 2 }, {})
assert(no_overlap.scores.short == 0 and no_overlap.scores.average == 0, "nonmatching query yields zero")
print("WSD BM25 tests passed")