local Lesk = require("lexiread/lesk")

local root = arg and arg[1] or "."
local function occurrence(text, word, start)
    local position = assert(text:find(word, start or 1, true))
    return position
end

local function sense(id, tokens)
    return { id = id, gloss = id .. " gloss", signature = tokens }
end

local function selectClearWinner()
    local entry = { key = "bank", senses = {
        sense("financial", { "money", "deposit", "account" }),
        sense("river", { "water", "shore", "boat" }),
    } }
    local text = "I went to the bank to deposit money and open my account."
    local result = Lesk.select(entry, text, occurrence(text, "bank"))
    assert(result.status == "selected", result.fallback_reason)
    assert(result.sense_id == "financial", result.sense_id)
    assert(result.gloss == "financial gloss", result.gloss)
    assert(result.scores.financial == 3, result.scores.financial)
    assert(result.scores.river == 0, result.scores.river)
    assert(result.context_tokens == 5, result.context_tokens)
end

local function tiedScoresKeepBaseline()
    local entry = { senses = {
        sense("first", { "money", "deposit" }), sense("second", { "money", "deposit" }),
    } }
    local text = "The bank holds money and a deposit."
    local result = Lesk.select(entry, text, occurrence(text, "bank"))
    assert(result.status == "tie", result.status)
    assert(result.sense_id == nil, result.sense_id)
    assert(result.fallback_reason == "tie", result.fallback_reason)
end

local function weakOverlapKeepsBaseline()
    local entry = { senses = {
        sense("financial", { "money", "deposit" }), sense("river", { "water", "shore" }),
    } }
    local text = "A bank needs money only."
    local result = Lesk.select(entry, text, occurrence(text, "bank"))
    assert(result.status == "weak_signal", result.status)
    assert(result.scores.financial == 1, result.scores.financial)
    assert(result.scores.river == 0, result.scores.river)
end

local function missingSenseKeepsBaseline()
    local text = "A bank."
    local position = occurrence(text, "bank")
    assert(Lesk.select(nil, text, position).status == "no_senses")
    assert(Lesk.select({ senses = {} }, text, position).status == "no_senses")
end

local function missingContextKeepsBaseline()
    local entry = { senses = { sense("financial", { "money", "deposit" }) } }
    assert(Lesk.select(entry, "", 1).status == "no_context")
    assert(Lesk.select(entry, "River water.", 50).status == "no_context")
end

local function caseSensitiveLemmaLookup()
    local data = { entries = {
        march = { key = "march", senses = { sense("walk", { "walk", "step" }) } },
        March = { key = "March", senses = { sense("month", { "february", "april" }) } },
    } }
    local march_text = "They march with a steady walk and step."
    local month_text = "March sits between February and April."
    assert(Lesk.select_for(data, "march", march_text, occurrence(march_text, "march")).sense_id == "walk")
    assert(Lesk.select_for(data, "March", month_text, occurrence(month_text, "March")).sense_id == "month")
    local upper_text = march_text:gsub("march", "MARCH")
    assert(Lesk.select_for(data, "MARCH", upper_text, occurrence(upper_text, "MARCH")).sense_id == "walk")
end

local function foldsOrdinaryEnglishMorphology()
    local entry = { senses = {
        sense("geology", { "layer", "rock", "deposit" }),
        sense("society", { "class", "wealth", "status" }),
    } }
    local text = "The stratum contains deposited layers of rock."
    local result = Lesk.select(entry, text, occurrence(text, "stratum"), { surface = "stratum" })
    assert(result.status == "selected", result.status)
    assert(result.sense_id == "geology", result.sense_id)
    assert(result.scores.geology == 3, result.scores.geology)
end

local function longUtf8SentenceStaysWithinByteAndWordCaps()
    local text = string.rep("résumé ", 100) .. "bank deposit money account " .. string.rep("naïve ", 100)
    local result = Lesk.select({ senses = {
        sense("financial", { "money", "deposit", "account" }),
        sense("river", { "water", "shore", "boat" }),
    } }, text, occurrence(text, "bank"))
    assert(result.status == "selected", result.status)
    assert(result.sense_id == "financial", result.sense_id)
    assert(result.window_bytes <= 512, result.window_bytes)
    assert(result.truncated == true)
    assert(not result.window_text:match("^[\128-\191]"), "cut starts inside UTF-8")
    assert(not result.window_text:match("[\194-\244]$"), "cut ends inside UTF-8")
end

local function samePageOccurrencesUseTheirOwnPositions()
    local entry = { senses = {
        sense("financial", { "money", "deposit", "account" }),
        sense("river", { "water", "shore", "boat" }),
    } }
    local text = "The bank offers deposit accounts and money transfers to every customer in town "
        .. "during ordinary weekdays across several local districts near home. "
        .. "The bank beside river water has a muddy boat near shore."
    local first = occurrence(text, "bank")
    local second = occurrence(text, "bank", first + 1)
    local financial = Lesk.select(entry, text, first)
    local river = Lesk.select(entry, text, second)
    assert(financial.sense_id == "financial", financial.sense_id)
    assert(river.sense_id == "river", river.sense_id)
end

local function runtimeSenseInventoryUsesCanonicalEntries()
    local data = require("lexiread/lesk_data")
    local entry, key = Lesk.lookup(data, "insulated", "insulate")
    assert(key == "insulate", key)
    assert(entry and entry.senses and #entry.senses == 2, "canonical sense adapter")
end

local function wholeAccentedCuesScoreWithoutAsciiFragments()
    local entry = { key = "bank", senses = {
        sense("whole", { "naïve", "café" }),
        sense("fragments", { "na", "caf" }),
    } }
    local result = Lesk.select(entry, "bank naïve café", 1)
    assert(result.sense_id == "whole", result.sense_id)
    assert(result.scores.whole == 2 and result.scores.fragments == 0, "only whole cues score")
    assert(Lesk.prepare("Élan naïve café", 1).status == "ready", "accent-initial target is found")
end

local function unsupportedUnicodeDoesNotProducePartialCues()
    local entry = { key = "bank", senses = { sense("fragments", { "café", "money" }) } }
    local result = Lesk.select(entry, "bank caféЖmoney", 1)
    assert(result.scores.fragments == 0, "unsupported adjoining script cannot create fragments")
    assert(result.unsupported_tokens == 1, "unsupported context token is counted")
    local joiner = Lesk.select(entry, "bank café⁠money", 1)
    assert(joiner.scores.fragments == 0 and joiner.unsupported_tokens == 1, "word joiner cannot create cues")
    local invalid = Lesk.select(entry, "bank café'" .. string.char(255) .. "money", 1)
    assert(invalid.scores.fragments == 0 and invalid.unsupported_tokens == 1, "invalid UTF-8 cannot create cues")
end
wholeAccentedCuesScoreWithoutAsciiFragments()
unsupportedUnicodeDoesNotProducePartialCues()

local function typographicQuotesPreserveTargetAndInvariantCues()
    local entry = { key = "bank", senses = {
        sense("species", { "species", "series" }),
        sense("other", { "money" }),
    } }
    local text = "“bank” species series"
    local guillemets = "«bank» species series"
    assert(Lesk.prepare(guillemets, occurrence(guillemets, "bank")).status == "ready", "guillemets are boundaries")
    local result = Lesk.select(entry, text, occurrence(text, "bank"))
    assert(result.scores.species == 2 and result.scores.other == 0, "whole invariant words score")
    local missing = Lesk.prepare("bankЖ", 1)
    assert(missing.status == "no_context" and missing.unsupported_tokens == 1, "unsupported target is reported")
end
typographicQuotesPreserveTargetAndInvariantCues()

selectClearWinner()
runtimeSenseInventoryUsesCanonicalEntries()
tiedScoresKeepBaseline()
weakOverlapKeepsBaseline()
missingSenseKeepsBaseline()
missingContextKeepsBaseline()
caseSensitiveLemmaLookup()
foldsOrdinaryEnglishMorphology()
longUtf8SentenceStaysWithinByteAndWordCaps()
samePageOccurrencesUseTheirOwnPositions()
print("Lesk tests passed")
