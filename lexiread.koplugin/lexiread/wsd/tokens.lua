local Data = require("lexiread/lesk_data")
local Words = require("lexiread/words")

local Tokens = {}
local STOPWORDS = {}
for _, word in ipairs(Data.stopwords) do STOPWORDS[word] = true end

function Tokens.normal(token)
    local key = Words.key(token:gsub("’", "'"))
    if key == "" or STOPWORDS[key] then return "" end
    key = key:gsub("'s$", "")
    if #key > 4 and key:sub(-3) == "ies" then return key:sub(1, -4) .. "y" end
    if #key > 4 and key:sub(-3) == "ied" then return key:sub(1, -4) .. "y" end
    if #key > 5 and key:sub(-3) == "ing" then
        key = key:sub(1, -4)
    elseif #key > 4 and key:sub(-2) == "ed" then
        key = key:sub(1, -3)
    elseif #key > 4 and (key:sub(-4) == "ches" or key:sub(-4) == "shes"
        or key:sub(-4) == "sses" or key:sub(-3) == "xes" or key:sub(-3) == "zes") then
        key = key:sub(1, -3)
    elseif #key > 3 and key:sub(-1) == "s" and key:sub(-2) ~= "ss" then
        key = key:sub(1, -2)
    end
    local last, previous = key:sub(-1), key:sub(-2, -2)
    if last == previous and last:match("[bdgmnprt]") then key = key:sub(1, -2) end
    return key
end

function Tokens.is_content(normalized)
    return normalized ~= "" and not STOPWORDS[normalized]
end

local function wsd_tokens(prepared)
    local text = prepared.window_text
    if not text:find("’", 1, true) then return prepared.tokens, prepared.target_index end
    local result, target, cursor = {}, nil, 1
    local anchor = prepared.tokens[prepared.target_index].first
    while true do
        local first, last = text:find("[A-Za-z]+", cursor)
        if not first then break end
        local quote = text:sub(last + 1, last + 3) == "’" and 3
            or (text:sub(last + 1, last + 1) == "'" and 1 or 0)
        if quote > 0 then
            local next_first, next_last = text:find("[A-Za-z]+", last + quote + 1)
            if next_first == last + quote + 1 then last = next_last end
        end
        result[#result + 1] = { text = text:sub(first, last), first = first, last = last }
        if first <= anchor and anchor <= last then target = #result end
        cursor = last + 1
    end
    assert(target, "Prepared target must remain in the WSD token stream")
    return result, target
end

-- Raw positions are retained even for target forms and stopwords: removing them
-- would make non-adjacent words appear to form a collocation.
function Tokens.content(prepared, surface, config, unique_only)
    if prepared.status ~= "ready" then return prepared end
    config = config or {}
    local all, target = prepared.tokens, prepared.target_index
    if not unique_only then all, target = wsd_tokens(prepared) end
    local radius = config.window_tokens or 10
    local first, last = math.max(1, target - radius), math.min(#all, target + radius)
    local key = Tokens.normal(config.surface or surface or "")
    local result = {
        status = "ready", unique = {}, context_tokens = 0,
        window_text = prepared.window_text, truncated = prepared.truncated,
        target_index = target - first + 1,
    }
    if not unique_only then result.counts, result.tokens = {}, {} end
    for index = first, last do
        local token = all[index]
        local normalized = Tokens.normal(token.text)
        local excluded = index == target or normalized == key
        if not unique_only then
            result.tokens[#result.tokens + 1] = {
                text = token.text, first = token.first, last = token.last,
                normalized = normalized, original_index = index, excluded = excluded,
            }
        end
        if not excluded and Tokens.is_content(normalized) then
            if not result.unique[normalized] then
                result.unique[normalized] = true
                result.context_tokens = result.context_tokens + 1
            end
            if not unique_only then
                result.counts[normalized] = (result.counts[normalized] or 0) + 1
            end
        end
    end
    return result
end

function Tokens.adjacent(content, left, right)
    local a, b = content.tokens[left], content.tokens[right]
    if not a or not b or right ~= left + 1 or a.excluded or b.excluded
        or b.original_index ~= a.original_index + 1 then
        return false
    end
    return content.window_text:sub(a.last + 1, b.first - 1):match("^%s+$") ~= nil
end

return Tokens
