local Observer = require("lexiread/lesk_observer")

local data = { entries = {
    bank = { key = "bank", senses = {
        { id = "financial", gloss = "financial", signature = { "deposit", "money", "account" } },
        { id = "river", gloss = "river", signature = { "water", "shore", "boat" } },
    } },
} }

local function candidate(id, text, position, lemma, surface)
    return {
        candidate_id = id, lemma = lemma or "bank", surface = surface or "bank",
        locator = "node." .. tostring(position), sentence = text, target_byte = position,
    }
end

local financial = "The bank offers deposit accounts and money transfers to every customer in town "
    .. "during ordinary weekdays across several local districts near home. The bank beside river water has a muddy boat near shore."
local first = assert(financial:find("bank", 1, true))
local second = assert(financial:find("bank", first + 1, true))
local scope = { document = "book", page = 1, layout = "28/175/430x620" }

local function capsAtTwelve()
    local observer = Observer.new({ data = data })
    local rows = {}
    for index = 1, 13 do
        local position = assert(financial:find("bank", 1, true))
        rows[index] = candidate("case-" .. index, financial, position)
    end
    local results, summary = observer:score_page(rows, scope)
    assert(#results == 12, #results)
    assert(summary.considered == 12, summary.considered)
    assert(summary.overflow == 1, summary.overflow)
end

local function usesOccurrencePositionAndPageLayoutLifetime()
    local observer = Observer.new({ data = data })
    local two = { candidate("financial", financial, first), candidate("river", financial, second) }
    local first_results = observer:score_page(two, scope)
    assert(first_results[1].sense_id == "financial", first_results[1].sense_id)
    assert(first_results[2].sense_id == "river", first_results[2].sense_id)
    local cached = observer:score_page(two, scope)
    assert(cached[1].cached and cached[2].cached, "same page/layout should hit result cache")
    local next_page = { document = "book", page = 2, layout = scope.layout }
    local turned = observer:score_page(two, next_page)
    assert(not turned[1].cached and not turned[2].cached, "page turn must not reuse results")
    local relaid_out = { document = "book", page = 2, layout = "32/160/620x430" }
    local changed = observer:score_page(two, relaid_out)
    assert(not changed[1].cached and not changed[2].cached, "layout change must invalidate results")
end

local function reusesPreparedTokensWithoutResultCache()
    local observer = Observer.new({ data = data, cache_results = false })
    local rows = { candidate("same", financial, first) }
    observer:score_page(rows, scope)
    observer:score_page(rows, scope)
    assert(observer.stats.prepared_contexts == 1, observer.stats.prepared_contexts)
    assert(observer.stats.reused_contexts == 1, observer.stats.reused_contexts)
    assert(observer.stats.computed == 2, observer.stats.computed)
end

local function missingSenseIsObservableAndDoesNotConsumePreparedContext()
    local observer = Observer.new({ data = data })
    local rows = { candidate("missing", financial, first, "unknown", "unknown") }
    local results = observer:score_page(rows, scope)
    assert(results[1].status == "no_senses", results[1].status)
    assert(results[1].fallback_reason == "no_senses", results[1].fallback_reason)
    assert(observer.stats.prepared_contexts == 0, observer.stats.prepared_contexts)
end

capsAtTwelve()
usesOccurrencePositionAndPageLayoutLifetime()
reusesPreparedTokensWithoutResultCache()
missingSenseIsObservableAndDoesNotConsumePreparedContext()
print("Lesk observer tests passed")
