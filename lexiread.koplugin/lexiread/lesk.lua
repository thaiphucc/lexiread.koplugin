local Data = require("lexiread/lesk_data")
local Words = require("lexiread/words")

local Lesk = {}
local STOPWORDS = {}
for _, word in ipairs(Data.stopwords) do STOPWORDS[word] = true end

local function normal(token)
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

local function tokens(text)
    local result = {}
    for first, raw, last in text:gmatch("()([A-Za-z]+['’]?[A-Za-z]*)()") do
        result[#result + 1] = { text = raw, first = first, last = last - 1 }
    end
    return result
end

local function fallback(status, scores, context_count, text, truncated)
    return {
        status = status, fallback_reason = status, scores = scores,
        context_tokens = context_count, window_text = text, window_bytes = #text,
        truncated = truncated or false,
    }
end

local function continuation(byte)
    return byte and byte >= 128 and byte <= 191
end

local function boundedText(text, target_byte, maximum)
    if #text <= maximum then return text, target_byte, false end
    local from = math.max(1, target_byte - math.floor(maximum / 2))
    local to = math.min(#text, from + maximum - 1)
    if to - from + 1 < maximum then from = math.max(1, to - maximum + 1) end
    while from <= target_byte and continuation(text:byte(from)) do from = from + 1 end
    while to >= from and continuation(text:byte(to + 1)) do to = to - 1 end
    if from > 1 and not text:sub(from - 1, from - 1):match("%s") then
        local moved = false
        for index = from, to do
            if text:sub(index, index):match("%s") then
                from, moved = index + 1, true
                break
            end
        end
        if not moved then return end
    end
    if to < #text and not text:sub(to + 1, to + 1):match("%s") then
        local moved = false
        for index = to, from, -1 do
            if string.sub(text, index, index):match("%s") then
                to, moved = index - 1, true
                break
            end
        end
        if not moved then return end
    end
    if target_byte < from or target_byte > to or from > to then return end
    return text:sub(from, to), target_byte - from + 1, true
end

function Lesk.prepare(text, target_byte, config)
    if type(text) ~= "string" or text == "" or type(target_byte) ~= "number"
        or target_byte < 1 or target_byte > #text then
        return fallback("no_context", {}, 0, "")
    end
    config = config or {}
    local window, relative_byte, truncated = boundedText(text, target_byte, config.max_bytes or 512)
    if not window then return fallback("no_context", {}, 0, "", true) end
    local all = tokens(window)
    local target_index
    for index, token in ipairs(all) do
        if relative_byte >= token.first and relative_byte <= token.last then
            target_index = index
            break
        end
    end
    if not target_index then return fallback("no_context", {}, 0, window, truncated) end
    return {
        status = "ready", tokens = all, target_index = target_index,
        window_text = window, window_bytes = #window, truncated = truncated,
    }
end

function Lesk.select_prepared(entry, prepared, config)
    if prepared.status ~= "ready" then return prepared end
    if type(entry) ~= "table" or type(entry.senses) ~= "table" or #entry.senses == 0 then
        return fallback("no_senses", {}, 0, prepared.window_text, prepared.truncated)
    end
    config = config or {}
    local all, target_index, window, truncated = prepared.tokens, prepared.target_index,
        prepared.window_text, prepared.truncated
    local context = {}
    local context_count = 0
    local target_key = normal(config.surface or entry.key or "")
    local radius = config.window_tokens or 10
    local from, to = math.max(1, target_index - radius), math.min(#all, target_index + radius)
    for index = from, to do
        local normalized = normal(all[index].text)
        if index ~= target_index and normalized ~= target_key and normalized ~= ""
            and not STOPWORDS[normalized] and not context[normalized] then
            context[normalized] = true
            context_count = context_count + 1
        end
    end
    local scores = {}
    local best, second
    for _, candidate in ipairs(entry.senses) do
        local score = 0
        local seen = {}
        for _, token in ipairs(candidate.signature or {}) do
            local normalized = normal(token)
            if not seen[normalized] and context[normalized] then
                seen[normalized] = true
                score = score + 1
            end
        end
        scores[candidate.id] = score
        if not best or score > best.score then
            second = best
            best = { sense = candidate, score = score }
        elseif not second or score > second.score then
            second = { sense = candidate, score = score }
        end
    end
    local minimum = config.min_overlap or 2
    local margin = config.min_margin or 1
    local second_score = second and second.score or 0
    if best.score < minimum then
        return fallback("weak_signal", scores, context_count, window, truncated)
    end
    if best.score - second_score < margin then
        return fallback("tie", scores, context_count, window, truncated)
    end
    return {
        status = "selected", sense_id = best.sense.id, gloss = best.sense.gloss,
        scores = scores, context_tokens = context_count, window_text = window,
        window_bytes = #window, truncated = truncated,
    }
end

function Lesk.select(entry, text, target_byte, config)
    return Lesk.select_prepared(entry, Lesk.prepare(text, target_byte, config), config)
end

function Lesk.lookup(data, surface, canonical)
    if type(data) ~= "table" or type(data.entries) ~= "table" or type(surface) ~= "string" then return end
    local distinct = Words.caseHint(surface)
    local key = distinct and Words.key(surface) or canonical or Words.key(surface)
    if key == "" then return end
    local raw = data.entries[key]
    if not raw then return end
    if raw.senses then return raw, key end
    local cache = raw._lesk_entry_cache
    if not cache then
        cache = {}
        raw._lesk_entry_cache = cache
    end
    if not cache.entry then cache.entry = { key = key, senses = raw } end
    return cache.entry, key
end

function Lesk.select_for(data, surface, text, target_byte, config)
    local entry = Lesk.lookup(data, surface, config and config.canonical)
    return Lesk.select(entry, text, target_byte, config)
end

return Lesk
