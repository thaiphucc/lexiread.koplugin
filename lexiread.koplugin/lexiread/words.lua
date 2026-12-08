local Words = {}

function Words.clean(text)
    if type(text) ~= "string" or text:find("%z") then return "" end
    return (text:gsub("\194\160", " "):gsub("%s+", " "):gsub("^ ", ""):gsub(" $", ""))
end

function Words.key(text)
    local clean = Words.clean(text):gsub("’", "'")
    -- Keep non-ASCII text byte-exact. The tracker has no language or lemma data yet.
    if #clean > 512 then return "" end
    return (clean:gsub("[A-Z]", string.lower))
end

return Words
