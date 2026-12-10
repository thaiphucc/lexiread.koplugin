local Scoring = require("lexiread/wsd/scoring")
local Cosine = {}

-- The query norm includes all context terms, including terms outside the signatures.
function Cosine.score(content, entry, weights)
    local rejected = Scoring.reject(content, entry)
    if rejected then return rejected end
    local query, query_squared = {}, 0
    for term in pairs(content.counts) do query[#query + 1] = term end
    table.sort(query)
    for _, term in ipairs(query) do
        local value = content.counts[term] * weights.get(term)
        query[term] = value
        query_squared = query_squared + value * value
    end
    return Scoring.rank(content, entry, function(signature)
        signature.cosine_norms = signature.cosine_norms or {}
        local document_squared = signature.cosine_norms[weights]
        if not document_squared then
            document_squared = 0
            for _, term in ipairs(signature.ordered) do
                local weight = weights.get(term)
                document_squared = document_squared + weight * weight
            end
            signature.cosine_norms[weights] = document_squared
        end
        local dot = 0
        for _, term in ipairs(signature.ordered) do
            dot = dot + (query[term] or 0) * weights.get(term)
        end
        if query_squared == 0 or document_squared == 0 then return 0 end
        return dot / math.sqrt(query_squared * document_squared)
    end)
end

return Cosine
