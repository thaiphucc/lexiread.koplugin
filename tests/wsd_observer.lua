local Observer = require("lexiread/lesk_observer")

local data = { entries = { bank = { key = "bank", senses = {
    { id = "financial", gloss = "financial", signature = { "deposit", "money" } },
    { id = "river", gloss = "river", signature = { "water", "shore" } },
} } } }
local text = "The bank offers deposit money to customers. The bank beside river water has a muddy shore."
local first = assert(text:find("bank", 1, true))
local second = assert(text:find("bank", first + 1, true))
local scope = { document = "book", page = 1, layout = "28/175/430x620" }
local function candidate(id, position)
    return { candidate_id = id, lemma = "bank", surface = "bank", locator = "node." .. position,
        sentence = text, target_byte = position }
end

local function injectedScorerReceivesPreparedOncePerOccurrence()
    local calls = {}
    local scorer = {
        score = function(entry, prepared, config)
            calls[#calls + 1] = prepared
            return { status = "selected", sense_id = config.choice, gloss = config.choice,
                scores = { [config.choice] = 1 }, context_tokens = #prepared.tokens,
                window_text = prepared.window_text, truncated = false }
        end,
    }
    local observer = Observer.new({ data = data, score_function = scorer.score })
    local rows = { candidate("first", first), candidate("second", second) }
    local result = observer:score_page(rows, scope, { choice = "river" })
    assert(result[1].sense_id == "river" and result[2].sense_id == "river", "injected scorer selected")
    assert(#calls == 2, #calls)
    assert(calls[1].target_index ~= calls[2].target_index, "occurrence identity retained")
    local cached = observer:score_page(rows, scope, { choice = "river" })
    assert(cached[1].cached and cached[2].cached, "same occurrence cache hit")
    local other_choice = observer:score_page(rows, scope, { choice = "financial" })
    assert(not other_choice[1].cached, "scorer config must be part of result cache key")
    assert(other_choice[1].sense_id == "financial", "new scorer config used")
    assert(#calls == 4, "changed scorer config recomputes only its own results")
end

injectedScorerReceivesPreparedOncePerOccurrence()
print("WSD observer tests passed")