local Tokens = require("lexiread/wsd/tokens")

local Scoring = {}

function Scoring.reject(content, entry)
    if type(entry) ~= "table" or type(entry.senses) ~= "table" or #entry.senses == 0 then
        return { status = "no_senses", scores = {}, ranking = {},
                 context_tokens = content and content.context_tokens or 0 }
    end
    if not content or content.status ~= "ready" then
        return { status = content and content.status or "no_context", scores = {}, ranking = {}, context_tokens = 0 }
    end
end

function Scoring.signature(sense)
    if not sense._wsd_signature then
        local terms, ordered, length = {}, {}, 0
        for _, raw in ipairs(sense.signature or {}) do
            local term = Tokens.normal(raw)
            if Tokens.is_content(term) and not terms[term] then
                terms[term] = true
                ordered[#ordered + 1] = term
                length = length + 1
            end
        end
        table.sort(ordered)
        sense._wsd_signature = { terms = terms, ordered = ordered, length = length }
    end
    return sense._wsd_signature
end

function Scoring.rank(content, entry, score_sense, needs_signature)
    local rejected = Scoring.reject(content, entry)
    if rejected then return rejected end
    local scores, ranking = {}, {}
    for _, sense in ipairs(entry.senses) do
        local signature
        if needs_signature ~= false then signature = Scoring.signature(sense) end
        local score = score_sense(signature, sense)
        scores[sense.id] = score
        ranking[#ranking + 1] = { sense_id = sense.id, gloss = sense.gloss, score = score }
    end
    table.sort(ranking, function(a, b)
        if a.score == b.score then return a.sense_id < b.sense_id end
        return a.score > b.score
    end)
    return { status = "scored", scores = scores, ranking = ranking, context_tokens = content.context_tokens or 0 }
end

return Scoring
