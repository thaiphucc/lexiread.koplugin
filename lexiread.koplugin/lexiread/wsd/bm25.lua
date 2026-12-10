local Scoring = require("lexiread/wsd/scoring")
local BM25 = {}

-- Unique sense signatures have document term frequency one. Query frequency
-- is retained, so repeated context terms contribute proportionally.
function BM25.score(content, entry, stats, config)
    local rejected = Scoring.reject(content, entry)
    if rejected then return rejected end
    assert(type(stats) == "table" and type(stats.average_length) == "number" and stats.idf,
        "BM25 requires IDF and average signature length")
    if stats.average_length <= 0 then
        return { status = "no_senses", scores = {}, ranking = {}, context_tokens = content.context_tokens or 0 }
    end
    config = config or {}
    local k1, b = config.k1 or 1.5, config.b or 0.75
    assert(k1 > 0 and b >= 0 and b <= 1, "Invalid BM25 parameters")
    return Scoring.rank(content, entry, function(signature)
        local denominator = 1 + k1 * (1 - b + b * signature.length / stats.average_length)
        local multiplier = (k1 + 1) / denominator
        local score = 0
        for term in pairs(signature.terms) do
            local frequency = content.counts[term]
            if frequency then score = score + stats.idf.get(term) * multiplier * frequency end
        end
        return score
    end)
end

function BM25.average_length(data)
    local total, count = 0, 0
    for _, senses in pairs(data.entries) do
        for _, sense in ipairs(senses.senses or senses) do
            total = total + Scoring.signature(sense).length
            count = count + 1
        end
    end
    return count > 0 and total / count or 0
end

return BM25
