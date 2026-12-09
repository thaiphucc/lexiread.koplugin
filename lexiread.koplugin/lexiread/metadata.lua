local SQ3 = require("lua-ljsqlite3/init")
local logger = require("logger")

local Metadata = {}
local cache

local ENTRY_COLUMNS = {
    "word", "w_level", "s_level", "communication", "awl", "technical",
    "subject", "domain_all", "style", "length", "pos", "labels",
    "entry_keys", "entry_count",
}
local NUMERIC = {
    w_level = true, s_level = true, communication = true, awl = true,
    technical = true, subject = true, domain_all = true, style = true,
    length = true, entry_count = true,
}

local function module_path()
    local source = debug.getinfo(1, "S").source or ""
    local root = source:gsub("^@", ""):match("^(.*)[/\\]lexiread[/\\]metadata%.lua$")
    return root and (root .. "/lexiread-metadata.db") or nil
end

function Metadata.path(plugin_root)
    if type(plugin_root) == "string" and plugin_root ~= "" then
        return plugin_root .. "/lexiread-metadata.db"
    end
    return module_path()
end

function Metadata.available(path)
    path = path or Metadata.path()
    if not path then return false end
    local file = io.open(path, "rb")
    if not file then return false end
    file:close()
    return true
end

local function statement(data, sql)
    local ok, stmt = pcall(data.conn.prepare, data.conn, sql)
    if not ok or not stmt then
        logger.warn("LexiRead metadata: cannot prepare", tostring(stmt))
        return
    end
    return stmt
end

local function readEntry(data, word)
    local stmt = data.entry_stmt
    local ok, values = pcall(function()
        stmt:reset():clearbind():bind(word)
        return stmt:step()
    end)
    if not ok or not values then return end
    local row = {}
    for index, name in ipairs(ENTRY_COLUMNS) do
        local value = values[index]
        if NUMERIC[name] and value ~= nil then value = tonumber(value) end
        row[name] = value
    end
    return row
end

local function readForm(data, surface)
    local stmt = data.form_stmt
    local ok, values = pcall(function()
        stmt:reset():clearbind():bind(surface)
        return stmt:step()
    end)
    if not ok or not values then return end
    return values[1]
end

function Metadata.load(path)
    path = path or Metadata.path()
    if not path then return end
    if cache and cache.path == path then return cache.data end
    local file = io.open(path, "rb")
    if not file then return end
    file:close()
    local ok, conn = pcall(SQ3.open, path)
    if not ok or not conn then
        logger.warn("LexiRead metadata: cannot open", path, tostring(conn))
        return
    end
    local data = { path = path, conn = conn, meta = {}, stats = {} }
    local ok_setup, err = pcall(function()
        data.entry_stmt = assert(statement(data, [[
            SELECT word, w_level, s_level, communication, awl, technical,
                subject, domain_all, style, length, pos, labels,
                entry_keys, entry_count
            FROM entries WHERE word = ?1;]]))
        data.form_stmt = assert(statement(data,
            "SELECT word FROM forms WHERE surface = ?1 LIMIT 1;"))
        local meta = statement(data, "SELECT key, value FROM meta;")
        local values, names = {}, {}
        while meta:step(values, names) do
            local row = {}
            for index, name in ipairs(names) do row[name] = values[index] end
            data.meta[row.key] = row.value
        end
        meta:close()
        data.stats.entries = tonumber(data.meta.entries) or 0
        data.stats.forms = tonumber(data.meta.forms) or 0
    end)
    if not ok_setup then
        logger.warn("LexiRead metadata: cannot read", path, tostring(err))
        pcall(function() conn:close() end)
        return
    end
    cache = { path = path, data = data }
    return data
end

function Metadata.lookup(path, surface)
    if type(surface) ~= "string" or surface == "" then return end
    local data = Metadata.load(path)
    if not data or not data.entry_stmt then return end
    local row = readEntry(data, surface)
    if row then return row, row.word end
    local canonical = readForm(data, surface)
    if not canonical then return end
    row = readEntry(data, canonical)
    if row then return row, canonical end
end

function Metadata.reset()
    if cache then
        local data = cache.data
        pcall(function() if data.entry_stmt then data.entry_stmt:close() end end)
        pcall(function() if data.form_stmt then data.form_stmt:close() end end)
        pcall(function() if data.conn then data.conn:close() end end)
    end
    cache = nil
end

return Metadata
