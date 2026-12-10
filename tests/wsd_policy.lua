local Policy = require("lexiread/wsd/policy")
local selected = Policy.select({
    { sense_id = "river", gloss = "river edge", score = 3 },
    { sense_id = "finance", gloss = "finance", score = 1 },
}, { min_score = 2, min_margin = 1 })
assert(selected.status == "selected" and selected.sense_id == "river", "clear result selected")
local tie = Policy.select({
    { sense_id = "river", score = 3 }, { sense_id = "finance", score = 3 },
}, { min_score = 0, min_margin = 0 })
assert(tie.status == "tie" and tie.fallback_reason == "tie", "exact tie falls back even at zero margin")
local near = Policy.select({ { sense_id = "a", score = 1 + 1e-14 }, { sense_id = "b", score = 1 } },
    { min_score = 0, min_margin = 0 })
assert(near.status == "tie", "rounding noise must not select a sense")
local zero = Policy.select({ { sense_id = "river", score = 0 } }, { min_score = 0, min_margin = 0 })
assert(zero.status == "weak_signal", "zero overlap never replaces baseline")
local weak = Policy.select({ { sense_id = "river", score = 1 } }, { min_score = 2, min_margin = 0 })
assert(weak.status == "weak_signal", "score below configured threshold falls back")
local missing = Policy.select({}, { min_score = 1, min_margin = 1 })
assert(missing.status == "no_senses", "missing senses fall back")
local ok = pcall(Policy.select, { { sense_id = "river", score = 1 } }, {})
assert(not ok, "unconfigured threshold must not silently select")
print("WSD policy tests passed")