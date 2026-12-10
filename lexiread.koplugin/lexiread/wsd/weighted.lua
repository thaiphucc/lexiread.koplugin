local Scoring = require("lexiread/wsd/scoring")
local Weighted = {}

function Weighted.score(content, entry, weights)
    return Scoring.rank(content, entry, function(signature)
        local score = 0
        for term in pairs(signature.terms) do
            if content.unique[term] then score = score + weights.get(term) end
        end
        return score
    end)
end

return Weighted
