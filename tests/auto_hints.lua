local AutoHints = require("lexiread/auto_hints")

local function row(word, w, s, comm, awl, length, extra)
    local value = {
        word = word, w_level = w, s_level = s, communication = comm,
        awl = awl and 1 or 0, length = length or #word,
    }
    for key, item in pairs(extra or {}) do value[key] = item end
    return value
end

local balanced = { mode = 2, awl = 1, technical = 0, subject = 0 }
local few = { mode = 1, awl = 1, technical = 0, subject = 0 }
local more = { mode = 3, awl = 1, technical = 0, subject = 0 }

local argument = row("argument", 1, 1, 3, false)
local however = row("however", 1, 2, 3, false)
local abandon = row("abandon", 3, nil, 2, true)
local analysis = row("analysis", 3, 3, 2, true)
local ubiquitous = row("ubiquitous", nil, nil, 1, false, 10, { style = -1 })
local conundrum = row("conundrum", nil, nil, nil, false, 9)
local band_two = row("peripheral", nil, nil, 2, false)
local technical_word = row("logarithm", nil, nil, 2, false, 9, { technical = 1, domain_all = 1 })
local subject_word = row("arbitration", nil, nil, 2, false, 11, { subject = 1, domain_all = 1 })

assert(AutoHints.classify(argument, balanced) == nil, "W1/S1 must never be automatic")
assert(AutoHints.classify(however, balanced) == nil, "W1 and Communication 3 must be excluded")
assert(AutoHints.classify(abandon, few).tier == 1, "AWL + W3 + band 2 is a strongest candidate")
assert(AutoHints.classify(abandon, { mode = 2, awl = 0 }).tier == 2,
    "Without AWL, W3 remains eligible in Balanced, not Few")
assert(AutoHints.classify(abandon, { mode = 1, awl = 0 }) == nil,
    "Few mode must not surface a non-AWL candidate")
assert(AutoHints.classify(analysis, few).tier == 1)
assert(AutoHints.classify(ubiquitous, balanced).tier == 2,
    "No W/S + Communication 1 is Balanced")
assert(AutoHints.classify(conundrum, more) == nil, "Words without W/S or a Communication band need an explicit lookup or request")
assert(AutoHints.classify(row("unlabelled", nil, nil, 0, true, 10,
    { technical = 1, domain_all = 1, style = 1 }), { mode = 3, awl = 1, technical = 1 }) == nil,
    "AWL, register and technical flags alone do not establish difficulty")
assert(AutoHints.classify(band_two, balanced) == nil, "No W/S and Communication 2 is outside Balanced")
assert(AutoHints.classify(band_two, more).tier == 3, "No W/S and Communication 2 enters only Broader support")
assert(AutoHints.classify(technical_word, more) == nil, "Technical-only words need an opt-in")
assert(AutoHints.classify(technical_word, { mode = 3, awl = 1, technical = 1 }).tier == 3)
assert(AutoHints.classify(subject_word, more) == nil, "Subject-only words need an opt-in")
assert(AutoHints.classify(subject_word, { mode = 3, awl = 1, subject = 1 }).tier == 3)
assert(AutoHints.classify(row("custom", nil, nil, 2, false, 9,
    { technical = 1, subject = 1, domain_all = 1 }),
    { mode = 3, awl = 1, technical = 1 }) == nil,
    "Both domain flags must be enabled when both labels apply")
assert(AutoHints.classify(row("custom", nil, nil, 2, false, 9,
    { technical = 1, subject = 1, domain_all = 1 }),
    { mode = 3, awl = 1, technical = 1, subject = 1 }).tier == 3)
assert(AutoHints.classify(row("short", nil, nil, 2, false, 6), more) == nil,
    "A very short no-W/S word is not a candidate")
assert(AutoHints.classify(row("lower", 3, 2, 2, true), balanced) == nil,
    "A word common in speech is not automatic reading help")

print("Automatic hint policy tests passed")
