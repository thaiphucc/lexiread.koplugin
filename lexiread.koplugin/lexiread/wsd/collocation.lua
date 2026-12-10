local Scoring = require("lexiread/wsd/scoring")
local Tokens = require("lexiread/wsd/tokens")
local Words = require("lexiread/words")
local Collocation = {}

local function matches(content, phrase)
    local tokens = content.tokens
    for start = 1, #tokens - #phrase + 1 do
        local matched = true
        for offset, expected in ipairs(phrase) do
            local index = start + offset - 1
            local token = tokens[index]
            local key = Tokens.is_content(token.normalized) and token.normalized or Words.key(token.text:gsub("’", "'"))
            if token.excluded or key ~= expected or (offset > 1 and not Tokens.adjacent(content, index - 1, index)) then
                matched = false
                break
            end
        end
        if matched then return true end
    end
    return false
end

function Collocation.score(content, entry, phrases)
    return Scoring.rank(content, entry, function(_, sense)
        local score = 0
        for _, phrase in ipairs(phrases.entries[sense.id] or {}) do
            if matches(content, phrase) then score = score + 1 end
        end
        return score
    end, false)
end

return Collocation
