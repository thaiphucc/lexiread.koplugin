local Words = require("lexiread/words")

local Context = {}
local ELLIPSIS = "…"
local MAX_PREVIEW_BYTES = 512
local abbreviations = {
    mr = true, mrs = true, ms = true, dr = true, st = true, prof = true, rev = true, no = true,
    ["e.g"] = true, ["i.e"] = true,
}
local closing = { '"', "'", "”", "’", ")", "]", "}" }

local function containsWord(text, key)
    if key == "" then return false end
    local start = 1
    while start <= #text do
        local first, last = text:find(key, start, true)
        if not first then return false end
        if not text:sub(first - 1, first - 1):match("[%w_]")
            and not text:sub(last + 1, last + 1):match("[%w_]") then
            return true
        end
        start = last + 1
    end
    return false
end

local function endAfterQuotes(text, after)
    while after <= #text do
        local next_after = after
        for _, quote in ipairs(closing) do
            if text:sub(after, after + #quote - 1) == quote then
                next_after = after + #quote
                break
            end
        end
        if next_after == after then break end
        after = next_after
    end
    return after
end

function Context.sentence(text, word, position)
    if not position then text = Words.clean(text):gsub("%s+([%.!?])", "%1") end
    local key = Words.key(word)
    if key == "" then return text end
    local from, search = 1, 1
    -- Preserve context supplied by KOReader even when it starts or ends with
    -- only part of a sentence. Do not discard the looked-up word.
    while search <= #text do
        local point, last = text:find("[.!?]+", search)
        if not point then break end
        search = endAfterQuotes(text, last + 1)
        if search > #text or text:sub(search, search):match("%s") then
            local before = text:sub(from, point - 1):match("([%a.]+)$") or ""
            local abbreviation = point == last and text:sub(point, point) == "."
                and (abbreviations[before:lower()] or (#before == 1 and before:match("%u")))
                and search < #text
            if not abbreviation then
                local sentence = Words.clean(text:sub(from, search - 1)):gsub("%s+([%.!?])", "%1")
                if position then
                    if position >= from and position < search then return sentence, true end
                elseif containsWord(sentence:gsub("[A-Z]", string.lower):gsub("’", "'"), key) then
                    return sentence, true
                end
                from = search
            end
        end
    end
    local tail = Words.clean(text:sub(from))
    if position then return tail, false end
    if containsWord(tail:gsub("[A-Z]", string.lower):gsub("’", "'"), key) then return tail end
    return text
end

-- fits checks the displayed width and the hard limit on lines. Try the full
-- sentence first. For an overflow, reserve space for the ellipsis as we
-- choose a prefix of complete words.
function Context.preview(text, fits)
    if #text <= MAX_PREVIEW_BYTES and fits(text) then return text end
    local ends = {}
    for after in text:gmatch("%S+()") do
        if after - 1 > MAX_PREVIEW_BYTES then break end
        ends[#ends + 1] = after - 1
    end
    local low, high = 0, #ends
    while low < high do
        local middle = math.ceil((low + high) / 2)
        local prefix = text:sub(1, ends[middle]) .. ELLIPSIS
        if fits(prefix) then low = middle else high = middle - 1 end
    end
    return low > 0 and text:sub(1, ends[low]) .. ELLIPSIS or ELLIPSIS
end

return Context
