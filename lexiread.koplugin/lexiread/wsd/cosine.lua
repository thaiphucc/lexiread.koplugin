local Scoring = require("lexiread/wsd/scoring")
local Cosine = {}

-- Project the query onto the union of this lemma's sense signatures. IDF is
-- stored only for signature vocabulary, never selected from evaluation text.
function Cosine.score(content, entry, weights)
    local rejected = Scoring.reject(content, entry)
    if rejected then return rejected end
    local query, query_squared = {}, 0
    for _, sense in ipairs(entry.senses) do
        for term in pairs(Scoring.signature(sense).terms) do
            local frequency = content.counts[term]
            if frequency and query[term] == nil then
                local value = frequency * weights.get(term)
                query[term] = value
                query_squared = query_squared + value * value
            end
        end
    end
    return Scoring.rank(content, entry, function(signature)
        local dot, document_squared = 0, 0
        for term in pairs(signature.terms) do
            local weight = weights.get(term)
            document_squared = document_squared + weight * weight
            dot = dot + (query[term] or 0) * weight
        end
        if query_squared == 0 or document_squared == 0 then return 0 end
        return dot / math.sqrt(query_squared * document_squared)
    end)
end

return Cosine
