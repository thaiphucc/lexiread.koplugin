local Adapter = dofile(assert(arg[1]) .. "/tools/wsd/native_adapter.lua")
local Observer = require("lexiread/lesk_observer")
local data = { entries = { bank = { key = "bank", senses = {
    { id = "financial", gloss = "money", signature = { "deposit", "money" } },
    { id = "river", gloss = "shore", signature = { "river", "water", "shore" } },
} } } }
local text = "bank deposit money quiet meadow distant birds clouds garden hillside village bank river water shore"
local first = assert(text:find("bank", 1, true))
local second = assert(text:find("bank", first + 1, true))
local candidates = {
    { candidate_id = "first", lemma = "bank", surface = "bank", sentence = text, target_byte = first, locator = "a" },
    { candidate_id = "second", lemma = "bank", surface = "bank", sentence = text, target_byte = second, locator = "b" },
}
for _, method in ipairs({ "weighted_lesk", "tfidf_cosine" }) do
    local observer = Observer.new({ data = data, score_function = Adapter.create(method, { min_score = 0, min_margin = 0 }) })
    local results = observer:score_page(candidates, { document = "book", page = 1, layout = "test" }, { window_tokens = 4 })
    assert(results[1].sense_id == "financial", method .. " first occurrence")
    assert(results[2].sense_id == "river", method .. " second occurrence")
    local cached = observer:score_page(candidates, { document = "book", page = 1, layout = "test" }, { window_tokens = 4 })
    assert(cached[1].cached and cached[2].cached, method .. " cache reuse")
    local next_page = observer:score_page(candidates, { document = "book", page = 2, layout = "test" }, { window_tokens = 4 })
    assert(not next_page[1].cached and not next_page[2].cached, method .. " page change clears cache")
end
print("WSD native adapter tests passed")
