local Wsd = require("lexiread/wsd")

local senses = {
    { id = "wordnet:1:1", text = "a financial institution that accepts deposits" },
    { id = "wordnet:1:2", text = "sloping land beside a body of water" },
}

local land = assert(Wsd.choose(senses, "They sat on the bank beside the water.", "bank"))
assert(land.id == "wordnet:1:2", "Water context must choose the land sense")
assert(land.score == 1 and land.matched[1] == "water", "Overlap evidence must be visible")
assert(land.index == 2)

local finance = assert(Wsd.choose(senses, "The financial institution approved the loan.", "bank"))
assert(finance.id == "wordnet:1:1", "Institution context must choose the financial sense")
assert(finance.score == 2, "Both financial and institution should match")

assert(Wsd.choose(senses, "", "bank") == nil, "Empty context must fall back")
assert(Wsd.choose(senses, "They sat on the bank beside the river.", "bank") == nil,
    "River context has no shared gloss token; Lesk slice must fall back")
assert(Wsd.choose(senses, "The bank was there.", "bank") == nil,
    "The headword and stopwords alone must not supply sense evidence")
assert(Wsd.choose(senses, "The bank was there.", nil) == nil,
    "No evidence must fall back even without a headword filter")

local tied = {
    { id = "a", text = "river bank" },
    { id = "b", text = "river side" },
}
assert(Wsd.choose(tied, "river", "bank") == nil, "A tied score must not guess")

local scaffold = {
    { id = "a", text = "the bank was there" },
    { id = "b", text = "the bank does this" },
}
assert(Wsd.choose(scaffold, "The bank was there, and it does this.", "bank") == nil,
    "Stopwords must not become evidence after plural normalization")

local phrasal = {
    { id = "p", text = "an account held at a bank" },
    { id = "q", text = "land beside the water" },
}
assert(Wsd.choose(phrasal, "He opened a bank account.", "bank account") == nil,
    "Tokens of a multiword headword must not supply evidence")

local plural = assert(Wsd.choose({ { id = "x", text = "a deposit of money" } },
    "The deposits were counted.", "bank"))
assert(plural.id == "x" and plural.matched[1] == "deposit",
    "Plain plural normalization must match a gloss token")

local ranked = Wsd.rank({ "a / b", { id = "m:1:1", text = "the river" } }, "river", "bank")
assert(#ranked == 2, "Delimiter text must remain one candidate")
assert(ranked[1].id == "m:1:1" and ranked[1].score == 1)
assert(ranked[2].id == nil and ranked[2].score == 0)
assert(Wsd.choose({ "a reason for a claim / a disagreement" }, "claim", "argument").score == 1,
    "Slash text is scored as one candidate, not split into senses")
local evidence_candidates = {
    { id = "day", text = "the specified day of the month" },
    { id = "escort", text = "a participant in a date", evidence = { "escort" } },
}
local evidence_match = assert(Wsd.choose(evidence_candidates,
    "They went on a date with her escort.", "date"))
assert(evidence_match.id == "escort" and evidence_match.matched[1] == "escort",
    "Synonym evidence must contribute to sense scoring")

local condition_candidates = {
    { id = "government", text = "the group of people comprising the government of a sovereign state" },
    { id = "condition", text = "a condition; a set of circumstances applying at any given time" },
}
local condition_match = assert(Wsd.choose(condition_candidates,
    "The patient was in a critical condition, a dangerous state.", "state"))
assert(condition_match.id == "condition" and condition_match.matched[1] == "condition",
    "Content words such as condition must remain sense evidence")

print("WSD tests passed")
