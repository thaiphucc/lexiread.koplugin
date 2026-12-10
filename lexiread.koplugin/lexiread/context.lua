local Words = require("lexiread/words")

local Context = {}
local ELLIPSIS = "…"
local MAX_PREVIEW_BYTES = 512
local abbreviations = {
    mr = true, mrs = true, ms = true, dr = true, st = true, prof = true, rev = true, no = true,
    ["e.g"] = true, ["i.e"] = true,
}
local closing = { '"', "'", "”", "’", ")", "]", "}" }

local function wordRange(text, key)
    if key == "" then return end
    local start = 1
    while start <= #text do
        local first, last = text:find(key, start, true)
        if not first then return end
        if not text:sub(first - 1, first - 1):match("[%w_]")
            and not text:sub(last + 1, last + 1):match("[%w_]") then
            return first, last
        end
        start = last + 1
    end
end

local function findWord(text, key)
    text = text:gsub("[A-Z]", string.lower)
    key = key:gsub("[A-Z]", string.lower)
    local first, last = wordRange(text, key)
    if key:find("'", 1, true) then
        local alternate_first, alternate_last = wordRange(text, key:gsub("'", "’"))
        if alternate_first and (not first or alternate_first < first) then
            return alternate_first, alternate_last
        end
    end
    return first, last
end

function Context.hasWord(text, word)
    return findWord(Words.clean(text), Words.key(word)) ~= nil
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

local function fragmentEdges(text)
    local head = text:gsub("^“%s*", ""):gsub("^‘%s*", ""):gsub('^["(]+%s*', "")
    local first_word = head:match("^([A-Za-z]+)")
    local quoted = text:match('^“.+”$') or text:match('^".+"$')
    local punctuation = text:match(".*()[.!?]")
    local ends_sentence = punctuation and endAfterQuotes(text, punctuation + 1) == #text + 1
    return not quoted and first_word and first_word:match("^%l+$") and text:sub(1, #"…") ~= "…",
        not quoted and not ends_sentence and text:sub(-#"…") ~= "…"
end

function Context.isComplete(text)
    if text == "" or text:sub(1, #"…") == "…" or text:sub(-#"…") == "…" then return false end
    local starts_late, ends_early = fragmentEdges(text)
    return not starts_late and not ends_early
end

function Context.markFragment(text)
    text = Words.clean(text)
    if text == "" then return text end
    local starts_late, ends_early = fragmentEdges(text)
    return (starts_late and ELLIPSIS .. " " or "") .. text .. (ends_early and ELLIPSIS or "")
end

function Context.dateTime(timestamp)
    -- @translators Short but unambiguous lookup date and time.
    local translate = require("gettext")
    return os.date(translate("%d %b %Y, %H:%M"), timestamp)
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
                    if position >= from and position < search then return sentence, true, from end
                elseif findWord(sentence, key) then
                    return sentence, true
                end
                from = search
            end
        end
    end
    local tail = Words.clean(text:sub(from))
    if position then return tail, false, from end
    if findWord(tail, key) then return tail end
    return text
end

-- fits measures the rendered layout. Keep an entire sentence when it fits,
-- otherwise keep whole words around the match and disclose both clipped edges.
function Context.preview(text, fits, word)
    if #text <= MAX_PREVIEW_BYTES and fits(text) then return text end
    local first, last = findWord(text, Words.key(word))
    local earliest = first and math.max(1, first - MAX_PREVIEW_BYTES) or 1
    local latest = last and last + MAX_PREVIEW_BYTES or MAX_PREVIEW_BYTES
    local tokens, anchor_start, anchor_end = {}
    for start, after in text:gmatch("()%S+()") do
        if start > latest then break end
        if after > earliest then
            local stop = after - 1
            local index = #tokens + 1
            tokens[index] = { start, stop }
            if first and start <= first and first <= stop then anchor_start = index end
            if last and start <= last and last <= stop then anchor_end = index end
        end
    end
    if #tokens == 0 then return ELLIPSIS end

    local function render(left, right)
        local start, stop = tokens[left][1], tokens[right][2]
        if stop - start + 1 > MAX_PREVIEW_BYTES then return end
        return (start > 1 and ELLIPSIS .. " " or "") .. text:sub(start, stop)
            .. (stop < #text and ELLIPSIS or "")
    end
    local function fitsRange(left, right)
        local candidate = render(left, right)
        return candidate and #candidate <= MAX_PREVIEW_BYTES and fits(candidate)
    end

    local function extendRight(left, keep)
        local low, high = keep, #tokens
        while low < high do
            local middle = math.ceil((low + high) / 2)
            if fitsRange(left, middle) then low = middle else high = middle - 1 end
        end
        return low
    end
    if not anchor_start or not anchor_end then
        local right = extendRight(1, 0)
        return right > 0 and render(1, right) or ELLIPSIS
    end
    if not fitsRange(anchor_start, anchor_end) then
        local match = text:sub(tokens[anchor_start][1], tokens[anchor_end][2])
        if #match + 2 * #ELLIPSIS <= MAX_PREVIEW_BYTES and fits(ELLIPSIS .. match .. ELLIPSIS) then
            return ELLIPSIS .. match .. ELLIPSIS
        end
        if #match + #ELLIPSIS <= MAX_PREVIEW_BYTES and fits(match .. ELLIPSIS) then return match .. ELLIPSIS end
        if #match <= MAX_PREVIEW_BYTES and fits(match) then return match end
        return ELLIPSIS
    end
    if fitsRange(1, anchor_end) then
        return render(1, extendRight(1, anchor_end))
    end

    local function extendLeft(keep, right)
        local low, high = 1, keep
        while low < high do
            local middle = math.floor((low + high) / 2)
            if fitsRange(middle, right) then high = middle else low = middle + 1 end
        end
        return low
    end
    local earliest_fit = extendLeft(anchor_start, anchor_end)
    local left = math.ceil((earliest_fit + anchor_start) / 2)
    local right = extendRight(left, anchor_end)
    return render(extendLeft(left, right), right)
end

return Context
