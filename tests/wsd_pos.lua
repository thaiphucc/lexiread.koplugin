local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local Pos = require("lexiread/wsd/pos")
local ranking = {
    { sense_id = "oewn-paint__1.06.00..", score = 2, gloss = "paint material" },
    { sense_id = "oewn-paint__2.36.00..", score = 2, gloss = "make a painting" },
}
local infinitive = Tokens.content(Lesk.prepare("to paint", 4), "paint", {})
local adjusted, inferred = Pos.adjust(ranking, infinitive)
assert(inferred == "v", "adjacent to marks a possible infinitive")
assert(adjusted[1].sense_id == "oewn-paint__2.36.00..", "verb gets a soft boost")
assert(adjusted[2].score > 0, "other POS is not eliminated")
local unclear = Tokens.content(Lesk.prepare("paint here", 1), "paint", {})
local unchanged, unknown = Pos.adjust(ranking, unclear)
assert(unknown == nil and unchanged == ranking, "unknown POS leaves scores unchanged")
local zero = Pos.adjust({ { sense_id = "oewn-paint__2.36.00..", score = 0 } }, infinitive)
assert(zero[1].score == 0, "POS alone cannot invent lexical evidence")
print("WSD POS tests passed")