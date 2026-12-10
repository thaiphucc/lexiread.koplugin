local Words = require("lexiread/words")
local Pos = {}
local sense_pos = { ["1"] = "n", ["2"] = "v", ["3"] = "a", ["4"] = "r", ["5"] = "a" }

function Pos.infer(content)
    if not content or content.status ~= "ready" or not content.tokens then return nil end
    local index = content.target_index
    local previous, target = content.tokens[index - 1], content.tokens[index]
    if not previous or not target or target.original_index ~= previous.original_index + 1 then return nil end
    if not content.window_text:sub(previous.last + 1, target.first - 1):match("^%s+$") then return nil end
    local cue = Words.key(previous.text)
    if cue == "to" then return "v" end
    if cue == "a" or cue == "an" or cue == "the" then return "n" end
    return nil
end

function Pos.adjust(ranking, content, config)
    local inferred = Pos.infer(content)
    if not inferred then return ranking, nil end
    config = config or {}
    local boost, penalty = config.pos_boost or 1.1, config.pos_penalty or 0.9
    assert(boost >= 1 and penalty > 0 and penalty <= 1, "Invalid soft POS weights")
    local adjusted = {}
    for _, candidate in ipairs(ranking) do
        local pos = sense_pos[candidate.sense_id:match("__([1-5])%.")]
        local factor = pos and (pos == inferred and boost or penalty) or 1
        adjusted[#adjusted + 1] = { sense_id = candidate.sense_id, gloss = candidate.gloss,
                                    score = candidate.score * factor }
    end
    table.sort(adjusted, function(a, b)
        if a.score == b.score then return a.sense_id < b.sense_id end
        return a.score > b.score
    end)
    return adjusted, inferred
end

return Pos
