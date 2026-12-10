local Weighted = require("lexiread/wsd/weighted")
local weights = { get = function(term) return ({ rare = 3, common = 1 })[term] or 0 end }
local content = { status = "ready", unique = { rare = true, common = true }, context_tokens = 2 }
local entry = { senses = {
    { id = "rare", gloss = "rare sense", signature = { "rare", "rare" } },
    { id = "common", gloss = "common sense", signature = { "common" } },
} }
local result = Weighted.score(content, entry, weights)
assert(result.scores.rare == 3, "duplicate signature terms must not inflate weighted overlap")
assert(result.scores.common == 1, "common overlap uses its own IDF")
assert(result.ranking[1].sense_id == "rare", "rarer overlap ranks first")
local empty = Weighted.score(content, { senses = {} }, weights)
assert(empty.status == "no_senses", empty.status)
local missing = Weighted.score({ status = "no_context" }, entry, weights)
local absent = Weighted.score({ status = "no_context" }, nil, weights)
assert(absent.status == "no_senses", "missing candidate remains visible even without context")
assert(missing.status == "no_context", missing.status)
print("WSD weighted tests passed")