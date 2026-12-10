local Words = {}

-- These spellings can refer to a different concept from their lowercase form.
-- A false value keeps a separate identity without supplying a bundled gloss.
local case_hints = {
    ABA = false,
    AID = false,
    ERA = false,
    March = "the month after February",
    May = "the month between April and June",
    Nice = "a French city on the Mediterranean",
    Polish = "from or relating to Poland",
    RIP = false,
    US = "United States of America",
}

function Words.clean(text)
    if type(text) ~= "string" or text:find("%z") then return "" end
    return (text:gsub("\194\160", " "):gsub("%s+", " "):gsub("^ ", ""):gsub(" $", ""))
end

function Words.caseHint(text)
    local hint = case_hints[Words.clean(text)]
    return hint ~= nil, hint or nil
end

function Words.key(text)
    local clean = Words.clean(text):gsub("’", "'")
    -- Keep non-ASCII text byte-exact. The tracker has no language or lemma data yet.
    if #clean > 512 then return "" end
    if case_hints[clean] ~= nil then return clean end
    return (clean:gsub("[A-Z]", string.lower))
end

return Words
