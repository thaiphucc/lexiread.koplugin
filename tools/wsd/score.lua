-- Development-only batch runner. Input is stripped of gold labels by score.py.
local root = assert(arg[1], "pass repository path")
local output = assert(arg[2], "pass output path")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path
local json = require("json")
local Data = require("lexiread/lesk_data")
local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local Weighted = require("lexiread/wsd/weighted")
local BM25 = require("lexiread/wsd/bm25")
local Cosine = require("lexiread/wsd/cosine")
local Collocation = require("lexiread/wsd/collocation")
local Pos = require("lexiread/wsd/pos")
local Phrases = require("lexiread/wsd_collocations")
local Idf = require("lexiread/wsd_idf")
local SignatureIdf = require("lexiread/wsd_idf_signatures")
local input = assert(json.decode(io.read("*a")))
local result = { dictionary_baseline = {}, simplified_lesk = {}, weighted_lesk = {}, weighted_signature_idf = {},
                 bm25 = {}, tfidf_cosine = {}, collocation = {}, pos_filter = {} }
local stats = { idf = Idf, average_length = BM25.average_length(Data) }

local function append(method, case, outcome, ranking)
    result[method][#result[method] + 1] = {
        candidate_id = case.candidate_id, status = outcome.status,
        fallback_reason = outcome.fallback_reason, sense_id = outcome.sense_id,
        gloss = outcome.gloss, baseline_gloss = case.baseline_gloss,
        scores = outcome.scores or {}, ranking = ranking or outcome.ranking or {},
        pos_inferred = outcome.pos_inferred,
        context_tokens = outcome.context_tokens or 0,
    }
end

for _, case in ipairs(input.cases) do
    local entry = Lesk.lookup(Data, case.surface, case.lemma)
    local prepared = Lesk.prepare(case.sentence, case.target_byte, {})
    local simple
    if entry then
        simple = Lesk.select_prepared(entry, prepared, {})
    else
        simple = Lesk.select_prepared(nil, { status = "ready", window_text = case.sentence or "", truncated = false }, {})
    end
    local content = Tokens.content(prepared, entry and entry.key or case.lemma, {})
    local simple_ranking = {}
    if entry and simple.scores then
        for _, sense in ipairs(entry.senses) do
            if simple.scores[sense.id] ~= nil then
                simple_ranking[#simple_ranking + 1] = { sense_id = sense.id, gloss = sense.gloss,
                                                       score = simple.scores[sense.id] }
            end
        end
        table.sort(simple_ranking, function(a, b)
            if a.score == b.score then return a.sense_id < b.sense_id end
            return a.score > b.score
        end)
    end
    append("dictionary_baseline", case, { status = "baseline", gloss = case.baseline_gloss })
    append("simplified_lesk", case, simple, simple_ranking)
    append("weighted_lesk", case, Weighted.score(content, entry, Idf))
    append("weighted_signature_idf", case, Weighted.score(content, entry, SignatureIdf))
    append("bm25", case, BM25.score(content, entry, stats, {}))
    append("tfidf_cosine", case, Cosine.score(content, entry, Idf))
    append("collocation", case, Collocation.score(content, entry, Phrases))
    local pos_ranking, inferred = Pos.adjust(simple_ranking, content)
    local pos_scores = {}
    for _, candidate in ipairs(pos_ranking) do pos_scores[candidate.sense_id] = candidate.score end
    append("pos_filter", case, { status = #pos_ranking > 0 and "scored" or simple.status,
           scores = pos_scores, ranking = pos_ranking, context_tokens = simple.context_tokens,
           pos_inferred = inferred })
end

local file = assert(io.open(output, "wb"))
file:write(json.encode(result), "\n")
file:close()
