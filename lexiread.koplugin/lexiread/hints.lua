local DataStorage = require("datastorage")
local SQ3 = require("lua-ljsqlite3/init")
local logger = require("logger")
local HintQuality = require("lexiread/hint_quality")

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

local function fetch(word, sql)
    local key = type(word) == "string" and word:lower() or ""
    if key == "" then return end
    local conn = open()
    if not conn then return end
    local stmt = statements[sql]
    if not stmt then
        stmt = conn:prepare(sql)
        statements[sql] = stmt
    end
    local ok, row = pcall(function()
        stmt:reset():clearbind():bind(key)
        return stmt:step()
    end)
    if ok and row then return row[1] end
end

function Hints.lookup(word)
    local key = type(word) == "string" and word:lower() or ""
    if key == "" then return end
    local cached = cache[key]
    if cached ~= nil then return cached or nil end
    local result = fetch(key,
        "SELECT short_def FROM entries WHERE word = ?1 COLLATE NOCASE LIMIT 1;")
    if result and HintQuality.code(key, result) then result = nil end
    if count >= MAX_CACHE then cache = {}; count = 0 end
    cache[key] = result or false
    count = count + 1
    return result
end

-- The bundled glossary's 1-5 frequency band: 1 is the hardest vocabulary and
-- 5 the easiest. Keep it separate from the gloss so automatic hints can use a
-- transparent level rather than inferring difficulty from labels alone.
function Hints.difficulty(word)
    local value = fetch(word,
        "SELECT difficulty FROM entries WHERE word = ?1 COLLATE NOCASE LIMIT 1;")
    return value and tonumber(value) or nil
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
