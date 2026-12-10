-- Separate-process heap probe for bounded, warmed runtime data (not a device benchmark).
local root, method = assert(arg[1]), assert(arg[2])
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path
local socket = require("socket")
collectgarbage("collect")
local before = collectgarbage("count")
local started = socket.gettime()
local Data = require("lexiread/lesk_data")
local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local scorer, weights, stats
if method == "weighted_lesk" or method == "weighted_signature_idf" then
    scorer = require("lexiread/wsd/weighted")
    weights = require(method == "weighted_lesk" and "lexiread/wsd_idf" or "lexiread/wsd_idf_signatures")
elseif method == "bm25" then
    scorer, weights = require("lexiread/wsd/bm25"), require("lexiread/wsd_idf")
    stats = { idf = weights, average_length = scorer.average_length(Data) }
elseif method == "tfidf_cosine" then
    scorer, weights = require("lexiread/wsd/cosine"), require("lexiread/wsd_idf")
elseif method == "collocation" then
    scorer, weights = require("lexiread/wsd/collocation"), require("lexiread/wsd_collocations")
elseif method == "pos_filter" then
    scorer = require("lexiread/wsd/pos")
elseif method ~= "simplified_lesk" then
    error("Unknown resource probe method: " .. method)
end
local cold_ms = (socket.gettime() - started) * 1000
for lemma in pairs(Data.entries) do
    local entry = Lesk.lookup(Data, lemma, lemma)
    local text = lemma .. " river water shore organ balance shoe paddle house money account"
    local prepared = Lesk.prepare(text, 1)
    local content = Tokens.content(prepared, entry.key, {})
    if method == "simplified_lesk" then
        Lesk.select_prepared(entry, prepared, {})
    elseif method == "bm25" then
        scorer.score(content, entry, stats, {})
    elseif method == "pos_filter" then
        local simple = Lesk.select_prepared(entry, prepared, {})
        local ranking = {}
        for _, sense in ipairs(entry.senses) do
            ranking[#ranking + 1] = { sense_id = sense.id, gloss = sense.gloss, score = simple.scores[sense.id] or 0 }
        end
        scorer.adjust(ranking, content)
    else
        scorer.score(content, entry, weights)
    end
end
local live
if arg[3] == "page12" then
    assert(method == "weighted_lesk" or method == "tfidf_cosine", "Page stress is for native candidates")
    local Observer = require("lexiread/lesk_observer")
    local adapter = dofile(root .. "/tools/wsd/native_adapter.lua")
    local observer = Observer.new({ score_function = adapter.create(method, { min_score = 0, min_margin = 0 }),
                                    cache_results = false })
    local lemmas, rows = {}, {}
    for lemma in pairs(Data.entries) do lemmas[#lemmas + 1] = lemma end
    table.sort(lemmas)
    for index = 1, 12 do
        local lemma = lemmas[index]
        rows[index] = { candidate_id = tostring(index), lemma = lemma, surface = lemma, target_byte = 1,
                        locator = tostring(index), sentence = lemma .. " " .. string.rep("river water shore money value ", 16) }
    end
    local results, summary = observer:score_page(rows, { document = "probe", page = 1, layout = "probe" })
    assert(summary.considered == 12 and #results == 12, "Page stress must score 12 occurrences")
    for _, result in ipairs(results) do assert(result.status ~= "no_senses", "Stress candidate must have senses") end
    live = { observer, rows, results }
end
collectgarbage("collect")
local after = collectgarbage("count")
if live then assert(#live[2] == 12, "Page stress must remain live after collection") end
print(string.format("WSD_RESOURCE method=%s cold_load_ms=%.3f heap_before_kib=%.3f heap_after_kib=%.3f heap_delta_kib=%.3f",
    method, cold_ms, before, after, after - before))
