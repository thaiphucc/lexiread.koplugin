local DataStorage = require("datastorage")
local SQ3 = require("lua-ljsqlite3/init")
local logger = require("logger")
local HintQuality = require("lexiread/hint_quality")
local Words = require("lexiread/words")

local Hints = {}
Hints.SOURCE = "lexiread-hints"
local connection
local statements = {}
local cache = {}
local count = 0
local MAX_CACHE = 2048

local function open()
    if connection then return connection end
    local source = debug.getinfo(1, "S").source or ""
    local root = source:gsub("^@", ""):match("^(.*)[/\\]lexiread[/\\]hints%.lua$")
    local path = root and (root .. "/lexiread-hints.db")
        or (DataStorage:getDataDir() .. "/plugins/lexiread.koplugin/lexiread-hints.db")
    local ok, conn = pcall(SQ3.open, path)
    if not ok or not conn then
        logger.warn("LexiRead hints: cannot open bundled glossary", path, tostring(conn))
        return nil
    end
    connection = conn
    return connection
end

function Hints.lookup(word)
    local is_case_alias, case_hint = Words.caseHint(word)
    if is_case_alias then
        if case_hint and not HintQuality.code(word, case_hint) then return case_hint end
        return
    end
    local key = Words.key(word)
    if key == "" then return end
    local cached = cache[key]
    if cached ~= nil then return cached or nil end
    local conn = open()
    if not conn then return end
    local stmt = statements.lookup
    if not stmt then
        stmt = conn:prepare("SELECT short_def FROM entries WHERE word = ?1 COLLATE NOCASE LIMIT 1;")
        statements.lookup = stmt
    end
    local ok, rows = pcall(function()
        stmt:reset():clearbind():bind(key)
        return stmt:step()
    end)
    local result
    if ok and rows then result = rows[1] end
    if result and HintQuality.code(key, result) then
        result = nil
    end
    if count >= MAX_CACHE then cache = {}; count = 0 end
    cache[key] = result or false
    count = count + 1
    return result
end

function Hints.close()
    for _, stmt in pairs(statements) do pcall(function() stmt:close() end) end
    statements = {}
    cache = {}
    count = 0
    if connection then pcall(function() connection:close() end) end
    connection = nil
end

return Hints
