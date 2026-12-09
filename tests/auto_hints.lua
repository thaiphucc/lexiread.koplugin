local AutoHints = require("lexiread/auto_hints")

local function row(word, difficulty, extra)
    local value = {
        word = word, difficulty = difficulty,
        w_level = nil, s_level = nil, communication = nil,
        awl = 0, technical = 0, subject = 0, domain_all = 0,
        style = 0, length = #word,
    }
    for key, item in pairs(extra or {}) do value[key] = item end
    return value
end

local balanced = { level = 3, specialized = 1 }
local few = { level = 2, specialized = 1 }
local more = { level = 5, specialized = 1 }

-- Difficulty 1 is hardest, 5 is easiest. Balanced shows levels 1-3.
assert(AutoHints.classify(row("refutation", 1), balanced).level == 1)
assert(AutoHints.classify(row("insulate", 2), balanced).level == 2)
assert(AutoHints.classify(row("ubiquitous", 3), balanced).level == 3)
assert(AutoHints.classify(row("bang", 4), balanced) == nil, "Common words must not be hinted at Balanced")
assert(AutoHints.classify(row("core", 5), balanced) == nil, "Easy words must not be hinted at Balanced")
assert(AutoHints.classify(row("briefly", 5), more), "Broader support includes easier words")
assert(AutoHints.classify(row("refutation", 1), few).level == 1, "Rare words stay in the smallest setting")
assert(AutoHints.classify(row("insulate", 2), few).level == 2)
assert(AutoHints.classify(row("ubiquitous", 3), few) == nil)
assert(AutoHints.classify(row("unknown", nil), more) == nil, "Unlabelled words need an explicit lookup")

-- Specialized terms: technical, subject, or AWL. Default policy gives them at
-- least level 2 so they do not appear at the Rare words setting.
local technical = row("logarithm", 1, { technical = 1, domain_all = 1 })
local subject = row("arbitration", 2, { subject = 1, domain_all = 1 })
local academic = row("analysis", 2, { awl = 1 })
assert(AutoHints.classify(technical, few).level == 2, "Technical words enter at level 2 by default")
assert(AutoHints.classify(subject, few).level == 2, "Subject words enter at level 2 by default")
assert(AutoHints.classify(academic, few).level == 2, "Academic words enter at level 2 by default")
assert(AutoHints.classify(row("analysis", 4, { awl = 1 }), few) == nil,
    "An easier academic word waits for the selected level")
assert(AutoHints.classify(technical, few).level == AutoHints.classify(technical, balanced).level)
assert(AutoHints.classify(technical, { level = 3, specialized = 2 }).level == 1,
    "Always include restores the word's own difficulty")
assert(AutoHints.classify(technical, { level = 5, specialized = 3 }) == nil,
    "Exclude removes specialized words entirely")
local general = row("refutation", 1)
assert(AutoHints.classify(general, { level = 5, specialized = 3 }).level == 1,
    "Exclude leaves general words untouched")
assert(AutoHints.classify(row("proof", 2, { technical = 1, subject = 1, domain_all = 0 }), balanced),
    "A multi-sense entry with a general sense is not specialized")
assert(AutoHints.classify(row("proof", 2, { technical = 1, subject = 1, domain_all = 1 }), balanced),
    "A specialized word at its own level is included")
assert(AutoHints.classify(row("proof", 5), balanced) == nil,
    "A common word is excluded by level even with domain labels")
assert(AutoHints.classify(row("proof", 5, { technical = 1, subject = 1, domain_all = 1 }),
    { level = 4, specialized = 1 }) == nil, "Specialized terms still respect the selected level")

-- Legacy metadata fallback: when the glossary has no difficulty, the old W/S
-- policy remains a conservative last resort for the transition.
local legacy = row("legacy", nil, { w_level = 3, communication = 1, awl = 1 })
local policy = AutoHints.classify(legacy, balanced)
assert(policy and policy.level == 2, "Legacy metadata can still supply a hint")
assert(AutoHints.classify(row("common", nil, { w_level = 1, communication = 3 }), balanced) == nil)

print("Automatic hint policy tests passed")