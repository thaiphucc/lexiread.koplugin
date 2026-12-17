local Wsd = {}

-- Function words and generic gloss scaffolding carry no sense evidence.
local STOPWORDS = {
    a = true, an = true, the = true, of = true, to = true, ["in"] = true, on = true,
    at = true, by = true, ["for"] = true, from = true, with = true, ["and"] = true,
    ["or"] = true, but = true, is = true, are = true, was = true, were = true,
    be = true, been = true, being = true, it = true, its = true, this = true,
    that = true, these = true, those = true, as = true, ["not"] = true, no = true,
    so = true, ["if"] = true, ["then"] = true, than = true, which = true, who = true,
    whom = true, whose = true, what = true, when = true, where = true, why = true,
    how = true, can = true, could = true, would = true, should = true, may = true,
    might = true, must = true, ["do"] = true, does = true, did = true, have = true,
    has = true, had = true, one = true, some = true, any = true, all = true,
    more = true, most = true, very = true, into = true, about = true, over = true,
    under = true, between = true, after = true, before = true, up = true,
    down = true, out = true, off = true, again = true, such = true, only = true,
    own = true, same = true, too = true, also = true, there = true, here = true,
    their = true, they = true, them = true, his = true, her = true, him = true,
    she = true, he = true, we = true, our = true, you = true, your = true,
    beside = true, through = true, around = true, used = true, make = true,
    made = true, way = true, kind = true, type = true, thing = true,
    something = true, someone = true, person = true, place = true, time = true,
    act = true, process = true, state = true, quality = true,
    having = true, relating = true, connected = true, involving = true,
}

local function normalizeToken(token)
    token = token:lower():gsub("’", "'")
    token = token:gsub("'s$", ""):gsub("^'+", ""):gsub("'+$", "")
    if STOPWORDS[token] then return "" end
    -- Only strip a plain plural ending; avoid guesses such as "houses" -> "hous".
    if #token > 3 and token:sub(-1) == "s" and token:sub(-2) ~= "ss" and token:sub(-2) ~= "us" then
        token = token:sub(1, -2)
        if STOPWORDS[token] then return "" end
    end
    return token
end

local function candidateText(candidate)
    if type(candidate) == "table" then return tostring(candidate.text or candidate.gloss or "") end
    return tostring(candidate or "")
end

function Wsd.tokens(text, word)
    local counts = {}
    local skip = {}
    if type(word) == "string" then
        for raw in word:gmatch("%a[%a']*") do
            local token = normalizeToken(raw)
            if token ~= "" then skip[token] = true end
        end
    end
    local source = tostring(text or "")
    for raw in source:gmatch("%a[%a']*") do
        local token = normalizeToken(raw)
        if #token >= 2 and not STOPWORDS[token] and not skip[token] then
            counts[token] = (counts[token] or 0) + 1
        end
    end
    return counts
end

-- Rank candidates by distinct content-token overlap with the reading context.
-- A candidate may be a string or a table carrying a stable sense id and text.
-- Delimiters inside candidate text are never interpreted as sense boundaries.
function Wsd.rank(candidates, context, word)
    local context_tokens = Wsd.tokens(context, word)
    local ranked = {}
    for index, candidate in ipairs(candidates or {}) do
        local text = candidateText(candidate)
        local candidate_tokens = Wsd.tokens(text, word)
        if type(candidate) == "table" and candidate.evidence then
            local evidence = type(candidate.evidence) == "table" and candidate.evidence
                or { candidate.evidence }
            for _, part in ipairs(evidence) do
                for token, count in pairs(Wsd.tokens(part, word)) do
                    candidate_tokens[token] = (candidate_tokens[token] or 0) + count
                end
            end
        end
        local matched, score = {}, 0
        for token in pairs(candidate_tokens) do
            if context_tokens[token] then
                score = score + 1
                matched[#matched + 1] = token
            end
        end
        table.sort(matched)
        ranked[#ranked + 1] = {
            index = index,
            id = type(candidate) == "table" and candidate.id or nil,
            text = text,
            score = score,
            matched = matched,
            candidate = candidate,
        }
    end
    table.sort(ranked, function(a, b)
        if a.score ~= b.score then return a.score > b.score end
        return a.index < b.index
    end)
    return ranked
end

-- Return the unique best candidate. Ties, empty context and zero evidence
-- return nil so callers can fall back to normal definition selection.
function Wsd.choose(candidates, context, word)
    local ranked = Wsd.rank(candidates, context, word)
    if #ranked == 0 or ranked[1].score <= 0 then return nil end
    if #ranked > 1 and ranked[2].score == ranked[1].score then return nil end
    return ranked[1]
end

return Wsd
