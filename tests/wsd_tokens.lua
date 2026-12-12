local Tokens = require("lexiread/wsd/tokens")
local Lesk = require("lexiread/lesk")

local function curlyApostrophePreservesContextAndTargetByte()
    local text = "café river’s bank beside river’s bank"
    local first = assert(text:find("bank", 1, true))
    local second = assert(text:find("bank", first + 1, true))
    for _, position in ipairs({ first, second }) do
        local value = Tokens.content(Lesk.prepare(text, position), "bank", {})
        assert(value.unique.river, "curly apostrophe preserves the river cue")
        assert(value.tokens[value.target_index].first == position, "target byte stays anchored after UTF-8")
    end
end
curlyApostrophePreservesContextAndTargetByte()

local function invariantNounDoesNotCollideWithTarget()
    local text = "new local news"
    local content = Tokens.content(Lesk.prepare(text, 1), "new", {})
    assert(content.unique.news, "news remains a distinct contextual cue from new")
    local reverse = Tokens.content(Lesk.prepare("news local new", 1), "news", {})
    assert(reverse.unique.new, "new remains a distinct contextual cue from news")
end
invariantNounDoesNotCollideWithTarget()

local function ordinaryPluralFormsStillMatch()
    assert(Tokens.normal("shows") == Tokens.normal("show"), "shows matches show")
    assert(Tokens.normal("skis") == Tokens.normal("ski"), "skis matches ski")
    assert(Tokens.normal("menus") == Tokens.normal("menu"), "menus matches menu")
end
ordinaryPluralFormsStillMatch()

local function unicodeTokensKeepWholeCuesAndBytePositions()
    local text = "bank naïve café river’s"
    local content = Tokens.content(Lesk.prepare(text, 1), "bank", {})
    assert(content.unique["naïve"] and content.unique["café"], "accented cues remain whole")
    assert(not content.unique.na and not content.unique.caf, "accented cues do not create ASCII fragments")
    assert(content.tokens[2].first == 6 and content.tokens[2].last == 11, "naïve byte span")
    assert(content.tokens[3].first == 13 and content.tokens[3].last == 17, "café byte span")
    assert(content.unique.river, "curly possessive remains a single cue")
end
unicodeTokensKeepWholeCuesAndBytePositions()

local function context() return Tokens.content({
    status = "ready",
    tokens = {
        { text = "bank", first = 1, last = 4 },
        { text = "deposit", first = 6, last = 12 },
        { text = "a", first = 14, last = 14 },
        { text = "deposit", first = 16, last = 22 },
        { text = "money", first = 24, last = 28 },
    },
    target_index = 1,
    window_text = "bank deposit a deposit money",
    truncated = false,
}, "bank", {}) end

local function countsAndRawPositionsArePreserved()
    local value = context()
    assert(value.status == "ready", value.status)
    assert(value.unique.deposit and value.unique.money, "unique content terms retained")
    assert(value.unique.bank == nil and value.unique.a == nil, "target and stopword excluded")
    assert(value.counts.deposit == 2, value.counts.deposit)
    assert(value.counts.money == 1, value.counts.money)
    assert(value.tokens[1].text == "bank", "original token order retained")
    assert(value.tokens[2].first == 6 and value.tokens[3].text == "a", "raw byte positions retained")
    local sequence = {}
    for _, token in ipairs(value.tokens) do sequence[#sequence + 1] = token.text end
    assert(table.concat(sequence, " ") == "bank deposit a deposit money", "raw sequence for n-grams")
    assert(value.window_text == "bank deposit a deposit money", "window metadata preserved")
    assert(value.target_index == 1, "target index preserved")
end

local function repeatedAndNormalizedTermsAreCountedOncePerOccurrence()
    local value = Tokens.content({
        status = "ready",
        tokens = {
            { text = "bank", first = 1, last = 4 },
            { text = "berries", first = 6, last = 12 },
            { text = "berries", first = 14, last = 20 },
            { text = "berry", first = 22, last = 26 },
        },
        target_index = 1,
        window_text = "bank berries berries berry",
        truncated = false,
    }, "bank", {})
    assert(value.counts.berry == 3, value.counts.berry)
    assert(value.unique.berry, "same normalized key remains unique")
end

local function invalidPreparedStateFailsClosed()
    local value = Tokens.content({ status = "no_context", window_text = "", truncated = true }, "bank", {})
    assert(value.status == "no_context", value.status)
    assert(value.window_text == "", "fallback metadata retained")
end


local function rawPositionsPreventJoiningAcrossTargetOrWindow()
    local value = Tokens.content({
        status = "ready",
        tokens = {
            { text = "river", first = 1, last = 5 },
            { text = "bank", first = 7, last = 10 },
            { text = "deposit", first = 12, last = 18 },
            { text = "money", first = 20, last = 24 },
        },
        target_index = 2,
        window_text = "river bank deposit money",
        truncated = true,
    }, "bank", { window_tokens = 1 })
    assert(#value.tokens == 3, "tokens outside the radius are excluded")
    assert(value.tokens[2].excluded, "target remains as an excluded separator")
    assert(value.tokens[1].original_index == 1 and value.tokens[3].original_index == 3,
        "raw indices do not join across the excluded target")
    assert(value.truncated, "clipped-window status retained")
    assert(not Tokens.adjacent(value, 1, 2), "n-gram cannot include the excluded target")
    assert(not Tokens.adjacent(value, 1, 3), "n-gram cannot jump across the target")
    assert(not Tokens.adjacent(value, 0, 1), "n-gram cannot cross the clipped left boundary")
    assert(not Tokens.adjacent(value, 3, 4), "n-gram cannot cross the clipped right boundary")
    local intact = context()
    assert(Tokens.adjacent(intact, 2, 3), "adjacent words are accepted")
    assert(Tokens.adjacent(intact, 3, 4), "a second adjacent span is accepted")
    assert(not Tokens.adjacent(intact, 2, 4), "n-gram cannot skip a stopword")
end
countsAndRawPositionsArePreserved()
repeatedAndNormalizedTermsAreCountedOncePerOccurrence()
invalidPreparedStateFailsClosed()
rawPositionsPreventJoiningAcrossTargetOrWindow()
print("WSD token tests passed")