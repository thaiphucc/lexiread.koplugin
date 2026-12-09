-- Suffixes only propose candidate bases for the explicit frames below; they
-- never reject a gloss merely for sharing a root with its headword.
local DERIVATIONAL_SUFFIXES = {
    "ization", "isation", "ability", "ibility", "iveness", "fulness",
    "ousness", "ational", "ically", "ication", "enness", "iness",
    "liness", "ation", "ition", "ingly", "edly", "ness", "ment",
    "tion", "sion", "ion", "ship", "hood", "ward", "wise", "like", "ling",
    "most", "ously", "ively", "ative", "less", "able", "ible", "ance",
    "ence", "ancy", "ency", "ally", "ably", "ibly", "ical", "ious",
    "eous", "ism", "ist", "let", "ette", "ing", "ed", "es", "ly",
    "al", "ic", "ive", "ous", "ity", "ety", "ty", "cy", "y", "e", "s",
}
local INFLECTION_SUFFIXES = { "ing", "ed", "es", "s", "ly" }
local NOMINAL_ENDINGS = {
    ity = true, ness = true, tion = true, ment = true,
    ance = true, ence = true, ship = true, hood = true,
}
local FRAME_HEADS = {
    quality = true, state = true, condition = true,
    act = true, process = true, fact = true,
}
local STATE_HEADS = { quality = true, state = true, condition = true }
local MANNER_ENDINGS = { manner = true, way = true, fashion = true }
local VOWELS = { a = true, e = true, i = true, o = true, u = true }
local TERMINAL_FRAGMENTS = {
    a = true, an = true, ["the"] = true, ["and"] = true, ["or"] = true,
    nor = true, but = true, because = true, although = true, though = true,
    which = true, who = true, whom = true, whose = true, ["if"] = true,
}
-- The runtime has no frequency table. A manner frame is accepted only when
-- its base looks like a familiar English formation. This preserves useful
-- hints such as "in an angry way" without accepting learned restatements such
-- as "in an ostensible manner".
local FAMILIAR_BASE_ENDINGS = {
    "y", "ly", "ful", "less", "ous", "eous", "en", "ern",
}

local function endsWith(text, suffix)
    return suffix == "" or text:sub(-#suffix) == suffix
end

local function addUnique(list, seen, value)
    if value ~= "" and not seen[value] then
        seen[value] = true
        list[#list + 1] = value
    end
end

local function baseVariants(base)
    local variants, seen = { base }, { [base] = true }
    addUnique(variants, seen, base .. "e")
    if base:sub(-1) == "i" then addUnique(variants, seen, base:sub(1, -2) .. "y") end
    local last = base:sub(-1)
    if #base > 3 and last == base:sub(-2, -2) and not VOWELS[last] then
        addUnique(variants, seen, base:sub(1, -2))
    end
    return variants
end

local function lemmaCandidates(word)
    word = word:lower()
    local found, seen = { word }, { [word] = true }
    local index = 1
    while index <= #found do
        local current = found[index]
        index = index + 1
        for _, suffix in ipairs(DERIVATIONAL_SUFFIXES) do
            if #current - #suffix >= 3 and endsWith(current, suffix) then
                local base = current:sub(1, #current - #suffix)
                local variants = baseVariants(base)
                if suffix == "ency" then
                    variants[#variants + 1] = base .. "ent"
                elseif suffix == "ancy" then
                    variants[#variants + 1] = base .. "ant"
                elseif suffix == "ization" or suffix == "isation"
                    or suffix == "ation" or suffix == "ition" then
                    variants[#variants + 1] = base .. "e"
                    variants[#variants + 1] = base .. "ing"
                    if suffix == "ation" then
                        -- distribution -> distributing, not only distribute.
                        variants[#variants + 1] = base .. "ing"
                    end
                elseif suffix == "ability" or suffix == "ibility" then
                    variants[#variants + 1] = base .. (suffix == "ability" and "able" or "ible")
                elseif suffix == "iness" or suffix == "liness" then
                    variants[#variants + 1] = base
                end
                for _, candidate in ipairs(variants) do addUnique(found, seen, candidate) end
            end
        end
    end
    return seen
end

local function tokenVariants(token)
    token = token:lower()
    local found, seen = { token }, { [token] = true }
    for _, suffix in ipairs(INFLECTION_SUFFIXES) do
        if #token - #suffix >= 3 and endsWith(token, suffix) then
            local base = token:sub(1, #token - #suffix)
            for _, candidate in ipairs(baseVariants(base)) do addUnique(found, seen, candidate) end
            if suffix == "ing" or suffix == "ed" then
                addUnique(found, seen, base .. "e")
                local last = base:sub(-1)
                if #base > 3 and last == base:sub(-2, -2) and not VOWELS[last] then
                    addUnique(found, seen, base:sub(1, -2))
                end
            end
        end
    end
    if #token > 4 and endsWith(token, "ied") then addUnique(found, seen, token:sub(1, -4) .. "y") end
    if #token > 4 and endsWith(token, "ies") then addUnique(found, seen, token:sub(1, -4) .. "y") end
    for index = 1, #found do
        local candidate = found[index]
        if candidate:find("s", 1, true) then addUnique(found, seen, (candidate:gsub("s", "z"))) end
    end
    for index = 1, #found do
        local candidate = found[index]
        if candidate:find("z", 1, true) then addUnique(found, seen, (candidate:gsub("z", "s"))) end
    end
    return seen
end

local function allLemmaWords(tokens, lemmas)
    local count = 0
    for _, token in ipairs(tokens) do
        if token ~= "a" and token ~= "an" and token ~= "the" then
            count = count + 1
            local matched = false
            for variant in pairs(tokenVariants(token)) do
                if lemmas[variant] then matched = true; break end
            end
            if not matched then return false end
        end
    end
    return count > 0
end

local function hasNominalEnding(word)
    for suffix in pairs(NOMINAL_ENDINGS) do
        if endsWith(word, suffix) then return true end
    end
    return false
end

local function familiarMannerBase(base)
    if #base <= 6 then return true end
    for _, suffix in ipairs(FAMILIAR_BASE_ENDINGS) do
        if #base > #suffix and endsWith(base, suffix) then return true end
    end
    return false
end

local function circularityCode(word, gloss)
    local lemmas = {}
    local any = false
    for candidate in pairs(lemmaCandidates(word)) do
        if #candidate >= 3 then lemmas[candidate] = true; any = true end
    end
    if not any then return end
    local text = gloss:lower():gsub("^[%s%.:;!?]+", ""):gsub("[%s%.:;!?]+$", "")
    local tokens = {}
    for token in text:gmatch("[a-z]+") do tokens[#tokens + 1] = token end
    if #tokens == 0 then return end
    if tokens[1] == "the" then table.remove(tokens, 1) end
    local count = #tokens
    if count == 0 then return end

    local frame, rest
    if count >= 3 and FRAME_HEADS[tokens[1]] and tokens[2] == "of" then
        frame = STATE_HEADS[tokens[1]] and "state_of_being" or "act_of"
        rest = {}
        for index = 3, count do rest[#rest + 1] = tokens[index] end
        if rest[1] == "being" then table.remove(rest, 1) end
    elseif count >= 4 and tokens[1] == "in" and (tokens[2] == "a" or tokens[2] == "an")
        and MANNER_ENDINGS[tokens[count]] then
        frame = "in_manner"
        rest = {}
        for index = 3, count - 1 do rest[#rest + 1] = tokens[index] end
    elseif count >= 3 and tokens[1] == "having" and (tokens[2] == "a" or tokens[2] == "an")
        and hasNominalEnding(word:lower()) then
        frame = "having"
        rest = {}
        for index = 3, count do rest[#rest + 1] = tokens[index] end
    elseif tokens[1] == "being" and count >= 2 then
        frame = "being"
        rest = {}
        for index = 2, count do rest[#rest + 1] = tokens[index] end
    elseif count == 1 then
        frame, rest = "being", tokens
    end
    if not frame or not allLemmaWords(rest, lemmas) then return end
    if frame == "in_manner" then
        local surface
        for _, token in ipairs(rest) do
            if token ~= "a" and token ~= "an" and token ~= "the" then
                if surface then surface = nil; break end
                surface = token
            end
        end
        if surface and surface ~= word:lower() and familiarMannerBase(surface) then return end
    end
    return "E_DERIVATIONAL_CIRCULARITY"
end

local function markupCode(text)
    if text:find("[[", 1, true) or text:find("]]", 1, true)
        or text:find("{{", 1, true) or text:find("}}", 1, true)
        or text:find("&%a+;") or text:find("&#%d+;")
        or text:find("<[%a/][^>]*>") then
        return "E_MARKUP"
    end
end

local function initialismListEnd(text)
    local compact = text:gsub("[%s%.!?]+$", "")
    local items = {}
    for item in compact:gmatch("[^,]+") do
        items[#items + 1] = item:gsub("^%s+", ""):gsub("%s+$", "")
    end
    if #items < 3 then return false end
    local last = items[#items]:gsub("^and%s+", "")
    if not last:match("^[A-Za-z]$") then return false end
    for index = 1, #items - 1 do
        if not items[index]:match("^[A-Za-z]$") then return false end
    end
    return true
end

local function fragmentCode(text)
    local last = text:sub(-1)
    if last:match("[,;:/%-]") or text:sub(-3) == "–" or text:sub(-3) == "—" then
        return "E_FRAGMENT"
    end
    for _, pair in ipairs({ { "(", ")" }, { "[", "]" }, { "{", "}" } }) do
        local _, opens = text:gsub("%" .. pair[1], "")
        local _, closes = text:gsub("%" .. pair[2], "")
        if opens ~= closes then return "E_FRAGMENT" end
    end
    local _, quotes = text:gsub('"', "")
    if quotes % 2 == 1 then return "E_FRAGMENT" end
    local token = text:match("([%w]+)['’]?[^%w]*$")
    if not token then return end
    token = token:lower()
    if not TERMINAL_FRAGMENTS[token] then return end
    if text:match("[%a]+:%s*[%a]%.?$") then return end
    local compact = text:gsub("[%s%.!?]+$", "")
    if compact:match("[A-Za-z]%.[A-Za-z]%.[A-Za-z%.]*$") then return end
    if initialismListEnd(text) then return end
    return "E_FRAGMENT"
end

local function qualityCode(word, text)
    return markupCode(text) or circularityCode(word, text) or fragmentCode(text)
end

local HintQuality = {}

function HintQuality.code(word, text)
    return qualityCode(word, text)
end

return HintQuality
