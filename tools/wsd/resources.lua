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
collectgarbage("collect")
local after = collectgarbage("count")
print(string.format("WSD_RESOURCE method=%s cold_load_ms=%.3f heap_before_kib=%.3f heap_after_kib=%.3f heap_delta_kib=%.3f",
    method, cold_ms, before, after, after - before))
