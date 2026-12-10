local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local Collocation = require("lexiread/wsd/collocation")
local entry = { key = "bank", senses = {
    { id = "river", gloss = "river", signature = {} },
    { id = "finance", gloss = "finance", signature = {} },
} }
local phrases = { entries = { river = { { "river", "shore" }, { "river", "water", "shore" } }, finance = {} } }

local text = "bank river water shore"
local content = Tokens.content(Lesk.prepare(text, 1), "bank", {})
local matching = Collocation.score(content, entry, phrases)
assert(matching.scores.river == 1, "adjacent trigram matches exactly once")
assert(matching.scores.finance == 0, "missing phrase yields zero")

local interrupted = "river bank shore"
local between = Tokens.content(Lesk.prepare(interrupted, 7), "bank", {})
local crossing = Collocation.score(between, entry, phrases)
assert(crossing.scores.river == 0, "phrase cannot jump across the target")

local clipped = Tokens.content(Lesk.prepare("bank river shore", 1), "bank", { window_tokens = 1 })
local beyond = Collocation.score(clipped, entry, phrases)
assert(beyond.scores.river == 0, "phrase cannot extend beyond the token window")

local uppercase = Tokens.content(Lesk.prepare("bank RIVER shore", 1), "bank", {})
assert(Collocation.score(uppercase, entry, phrases).scores.river == 1, "phrase matching normalizes case")
print("WSD collocation tests passed")