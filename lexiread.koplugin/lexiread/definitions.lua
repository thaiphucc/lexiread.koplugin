local Words = require("lexiread/words")
local util = require("util")

local Definitions = {}
local break_on = {
    div = true, p = true, li = true, dd = true, dt = true,
    blockquote = true, tr = true, h1 = true, h2 = true, h3 = true, h4 = true, h5 = true, h6 = true,
}
local POS = {
    n = true, v = true, adj = true, adv = true, prep = true, conj = true, pron = true,
    interj = true, num = true, det = true, abbr = true, phr = true, aux = true,
    vt = true, vi = true, a = true, ad = true, pl = true, sing = true,
    trans = true, intr = true, modal = true,
}

local function shorten(text, maximum)
    if #text <= maximum then return text end
    local last = maximum
    while last > 0 and text:byte(last + 1) >= 128 and text:byte(last + 1) < 192 do last = last - 1 end
    local prefix = text:sub(1, last)
    return (prefix:match("^(.*)%s+") or prefix) .. "…"
end

local MAX_HINT = 72
local MIN_CLAUSE = 24

local function conciseHint(text, word)
    if not text or text == "" then return end
    text = Words.clean(text)
    local key = Words.key(text)
    local wanted = Words.key(word)
    if key == "" or key == wanted then return end
    -- A dictionary line that is only the headword plus punctuation, or that
    -- starts with the headword followed by a colon, is an entry heading, not
    -- a definition.
    if key:sub(1, #wanted) == wanted then
        local rest = key:sub(#wanted + 1)
        if rest == "" or rest:match("^[%s%p]") then return end
    end
    if text:find("%.%.%.$") or text:find("…$") then return end
    if #text <= MAX_HINT then return text end
    -- Long entries can yield a useful leading clause. Only accept a complete
    -- clause; never paint a truncated fragment or an automatic ellipsis.
    local best
    for separator in text:gmatch("[,;] ?()") do
        local clause = text:sub(1, separator - 1):gsub("[%s,;:]+$", "")
        if #clause >= MIN_CLAUSE and #clause <= MAX_HINT then
            best = clause
            break
        end
    end
    return best
end

local function plain(text)
    text = text:gsub("<!%[CDATA%[(.-)%]%]>", "%1")
        :gsub("<[sS][cC][rR][iI][pP][tT][^>]*>.-</[sS][cC][rR][iI][pP][tT]%s*>", "")
        :gsub("<[sS][tT][yY][lL][eE][^>]*>.-</[sS][tT][yY][lL][eE]%s*>", "")
        :gsub("<[bB][rR][^>]*>", "\n")
        :gsub("</([%a%d]+)%s*>", function(tag)
            return break_on[tag:lower()] and "\n" or ""
        end):gsub("<[^>]*>", "")
    return util.htmlEntitiesToUtf8(text)
end

local function bracketDelta(line)
    local _, opens = line:gsub("%[", "")
    local _, closes = line:gsub("%]", "")
    return opens - closes
end

local function headwordScore(headword, word)
    local found = Words.key(headword or "")
    local wanted = Words.key(word)
    if found == "" or wanted == "" then return 0 end
    if found == wanted then return 2 end
    -- StarDict returns an inflected form's lemma for some dictionaries. Only
    -- accept it when the lemma is a prefix of the requested form; this keeps
    -- fuzzy neighbours such as "ostensible" out of an "ostensibly" lookup.
    if #found >= 3 and wanted:sub(1, #found) == found then return 1 end
    return 0
end

local function stripPreamble(line)
    local text = line:gsub("^[%s•·%-–—]+", "")
    for _ = 1, 4 do
        local before = text
        text = text:gsub("^%d+[%.%):]%s*", "")
            :gsub("^%(%d+%)%s*", "")
            :gsub("^%[%d+%]%s*", "")
        local pos, rest = text:match("^(%a+)%.%s+(.*)$")
        if pos and POS[pos:lower()] then text = rest end
        local pos2, number, rest2 = text:match("^(%a+)%.%s*(%d+)[%.%):]%s*(.*)$")
        if pos2 and number and POS[pos2:lower()] then text = rest2 end
        local pos3, number3, rest3 = text:match("^(%a+)%s+(%d+)[:%.]%s*(.*)$")
        if pos3 and number3 and POS[pos3:lower()] then text = rest3 end
        if text == before then break end
    end
    while true do
        local label, rest = text:match("^(%b())%s*(.*)$")
        if not label or #label > 48 or label:find("[%.%!%?]") then break end
        text = rest
    end
    return text
end

local function gloss(line, word)
    local text = stripPreamble(line)
    if text == "" or text:match("^[“\"]") then return end
    if text:match("^/.-/$") or text:match("^%[.-%]$") then return end
    local before, after = text:match("^(.-)%s+—%s+(.+)$")
    if before and before ~= "" and not before:find("[%?!]") and not before:find("%.[%s%)]") then
        text = after
    end
    before, after = text:match("^(.-)%s+%-%-%s+(.+)$")
    if before and before ~= "" and not before:find("[%?!]") and not before:find("%.[%s%)]") then
        text = after
    end
    text = text:gsub(';%s*".*$', "")
        :gsub(";%s*“.*$", "")
        :gsub("[;:,]+$", "")
        :gsub("%s*%[[Ss][Yy][Nn]:.*$", "")
        :gsub("%s*%[[Aa][Nn][Tt]:.*$", "")
        :gsub("%s*%[1913 Webster%]", "")
        :gsub("%s*%[[Ww]ebster%]", "")
        :gsub("%s*%[%-%-.*$", "")
        :gsub("{([^{}]+)}", "%1")
        :gsub("%s+%-%-%s*[%a][%w%._%-']*%.?%s*$", "")
    text = Words.clean(text)
    if text == "" or not text:find("%a") then return end
    if text:find("\\", 1, true) then return end
    if text:match("^[%p%s]+$") then return end
    if Words.key(text) == Words.key(word) then return end
    if POS[text:lower():gsub("%.", "")] then return end
    return text
end

local function fieldLine(line)
    if line:match("^%d+[%.%):]") or line:match("^%a+%s+%d+[:%.]") or line:match("^%a+:") then
        return true
    end
    if line:match("^/") then return true end
    local pos = line:match("^(%a+)%.")
    return pos ~= nil and POS[pos:lower()] == true
end

local CONTINUATION_WORDS = {
    a = true, an = true, the = true, of = true, ["or"] = true, ["and"] = true,
    to = true, ["in"] = true, on = true, ["for"] = true, with = true,
    by = true, as = true, at = true, from = true, into = true,
    than = true, that = true, which = true, who = true, whom = true,
    whose = true, its = true, their = true, his = true, her = true,
}

local function appendLogical(lines, current, line)
    if current == "" then return line end
    -- StarDict entries can be hard-wrapped inside one definition. Join only
    -- lowercase/punctuation continuations (or a capital after a function
    -- word), never a new sense or POS field.
    local trailing = current:match("([%a]+)[%s%p]*$")
    local continuation = not fieldLine(line)
        and not current:match("[%.%!%?…:;]$")
        and (line:match("^[a-z%)%]%,]") or current:match("%-$")
            or (trailing and CONTINUATION_WORDS[trailing:lower()]))
    if continuation then
        return current .. (current:match("%-$") and "" or " ") .. line
    end
    lines[#lines + 1] = current
    return line
end

local function linesFor(text, word)
    local lines = {}
    local depth = 0
    local current = ""
    for raw in text:gmatch("[^\r\n]+") do
        local line = Words.clean(raw)
        if line ~= "" then
            local delta = bracketDelta(line)
            if depth > 0 then
                depth = math.max(0, depth + delta)
            elseif delta > 0 and not line:match("^%[.-%]$]")
                and (line:find("\\", 1, true) or line:match("^%[")) then
                -- A headword/etymology preamble can span several bracketed
                -- lines. Inline [syn: ...] blocks are part of a definition.
                depth = delta
            elseif not line:match("^%[.-%]$]")
                and not line:match("^%{.-%}$")
                and not line:match("^[“\"]")
                and not line:find("\\", 1, true)
                and Words.key(line) ~= Words.key(word) then
                current = appendLogical(lines, current, line)
            end
        end
    end
    if current ~= "" then lines[#lines + 1] = current end
    return lines
end

function Definitions.conciseHint(text, word)
    return conciseHint(text, word)
end

function Definitions.find(results, source, word)
    local candidates = {}
    for index, result in ipairs(results or {}) do
        if result.dict == source and not result.no_result and type(result.definition) == "string" then
            local score = headwordScore(result.word, word)
            if score > 0 then
                candidates[#candidates + 1] = { result = result, score = score, index = index }
            end
        end
    end
    table.sort(candidates, function(a, b)
        if a.score ~= b.score then return a.score > b.score end
        return a.index < b.index
    end)
    for candidate_index, candidate in ipairs(candidates) do
        local lines = linesFor(plain(candidate.result.definition), word)
        for line_index, line in ipairs(lines) do
            local definition = gloss(line, word)
            local hint = conciseHint(definition, word)
            if hint then
                -- The first usable gloss is the card answer. The native popup
                -- still owns the complete entry with every sense and example.
                return definition, hint
            end
        end
    end
end

return Definitions
