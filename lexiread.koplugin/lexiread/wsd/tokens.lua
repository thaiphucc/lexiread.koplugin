local Data = require("lexiread/lesk_data")
local Words = require("lexiread/words")

local Tokens = {}
local STOPWORDS = {}
for _, word in ipairs(Data.stopwords) do STOPWORDS[word] = true end

-- Words.key preserves non-ASCII bytes. Recognize Latin letters and combining
-- marks; reject an entire mixed-script token rather than emit ASCII fragments.
local function codepoint(text, index)
    local a, b, c, d = text:byte(index, index + 3)
    if not a then return nil, 0 end
    if a < 128 then return a, 1 end
    if a >= 194 and a <= 223 and b and b >= 128 and b <= 191 then
        return (a - 192) * 64 + b - 128, 2
    end
    if a >= 224 and a <= 239 and b and b >= 128 and b <= 191
        and c and c >= 128 and c <= 191 then
        local point = (a - 224) * 4096 + (b - 128) * 64 + c - 128
        if point < 2048 or (point >= 55296 and point <= 57343) then return nil, 3 end
        return point, 3
    end
    if a >= 240 and a <= 244 and b and b >= 128 and b <= 191
        and c and c >= 128 and c <= 191 and d and d >= 128 and d <= 191 then
        local point = (a - 240) * 262144 + (b - 128) * 4096 + (c - 128) * 64 + d - 128
        if point < 65536 or point > 1114111 then return nil, 4 end
        return point, 4
    end
    return nil, 1
end

local function letter(point)
    return point and ((point >= 65 and point <= 90) or (point >= 97 and point <= 122)
        or (point >= 192 and point <= 214) or (point >= 216 and point <= 246)
        or (point >= 248 and point <= 591) or (point >= 768 and point <= 879))
end

local function boundary(point)
    return point and ((point < 128 and not letter(point) and point ~= 39)
        or point == 160 or point == 171 or point == 187
        or (point >= 8192 and point <= 8303 and point ~= 8217 and point ~= 8288))
end

function Tokens.scan(text)
    local result, rejected = {}, 0
    local first, after, unsupported
    local function flush()
        if first then
            if unsupported then
                rejected = rejected + 1
            else
                result[#result + 1] = { text = text:sub(first, after - 1), first = first, last = after - 1 }
            end
        end
        first, after, unsupported = nil, nil, nil
    end
    local index = 1
    while index <= #text do
        local point, width = codepoint(text, index)
        if letter(point) then
            first, after = first or index, index + width
        elseif point == 39 or point == 8217 then
            local following, following_width = codepoint(text, index + width)
            if first and following_width > 0 and not boundary(following) and following ~= 39 and following ~= 8217 then
                after = index + width
            else
                flush()
            end
        elseif boundary(point) then
            flush()
        else
            first, after, unsupported = first or index, index + width, true
        end
        index = index + width
    end
    flush()
    return result, rejected
end

-- Common invariant or singular nouns that a suffix-only rule would conflate
-- with another word. This list is not a general-purpose lemmatizer.
local SINGULAR_S = {
    news = true, series = true, species = true, analysis = true,
    basis = true, crisis = true, thesis = true, physics = true, economics = true,
}

function Tokens.normal(token)
    local key = Words.key(token:gsub("’", "'"))
    if key == "" or STOPWORDS[key] then return "" end
    key = key:gsub("'s$", "")
    if SINGULAR_S[key] then return key end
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


-- Raw positions are retained even for target forms and stopwords: removing them
-- would make non-adjacent words appear to form a collocation.
function Tokens.content(prepared, surface, config, unique_only)
    if prepared.status ~= "ready" then return prepared end
    config = config or {}
    local all, target = prepared.tokens, prepared.target_index
    local radius = config.window_tokens or 10
    local first, last = math.max(1, target - radius), math.min(#all, target + radius)
    local key = Tokens.normal(config.surface or surface or "")
    local result = {
        status = "ready", unique = {}, context_tokens = 0,
        window_text = prepared.window_text, truncated = prepared.truncated,
        unsupported_tokens = prepared.unsupported_tokens,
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
