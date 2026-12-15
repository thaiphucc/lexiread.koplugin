local SQ3 = require("lua-ljsqlite3/init")
local logger = require("logger")

local WordLabels = {}
WordLabels.SCHEMA_VERSION = 1
local MAX_CACHE = 2048

local LOOKUP_SQL = [[
    SELECT e.word, e.band, e.specialist, e.cefr, e.zipf_x100,
           e.l2_accuracy, e.l2_nobs, NULL, NULL, NULL
    FROM entries e
    WHERE e.word = ?1 COLLATE NOCASE
    UNION ALL
    SELECT e.word, f.band, e.specialist, e.cefr,
           COALESCE(f.zipf_x100, e.zipf_x100),
           COALESCE(f.l2_accuracy, e.l2_accuracy),
           COALESCE(f.l2_nobs, e.l2_nobs),
           f.zipf_x100, f.l2_accuracy, f.l2_nobs
    FROM forms f JOIN entries e ON e.word = f.word
    WHERE f.surface = ?1 COLLATE NOCASE
    LIMIT 1;
]]

local function valid_row(row)
    local band = row and tonumber(row[2])
    return band and band >= 1 and band <= 6 and band == math.floor(band)
end

local function finite(value)
    local number = tonumber(value)
    if not number or number ~= number or number == math.huge or number == -math.huge then
        return nil
    end
    return number
end

local function row_result(row)
    if not valid_row(row) then return end
    return {
        canonical = tostring(row[1]),
        band = tonumber(row[2]),
        specialist = tonumber(row[3]) == 1 and 1 or 0,
        cefr = finite(row[4]),
        zipf_x100 = finite(row[5]),
        l2_accuracy = finite(row[6]),
        l2_nobs = finite(row[7]),
        form_zipf_x100 = finite(row[8]),
        form_l2_accuracy = finite(row[9]),
        form_l2_nobs = finite(row[10]),
    }
end

local Handle = {}
Handle.__index = Handle

function Handle:logError(message, detail)
    if self.logged then return end
    self.logged = true
    logger.warn("LexiRead word labels:", self.path, message, tostring(detail or ""))
end

function Handle:close()
    if self.closed then return end
    self.closed = true
    for _, statement in pairs(self.statements) do
        pcall(function() statement:close() end)
    end
    self.statements = {}
    self.cache = {}
    self.count = 0
    if self.conn then
        pcall(function() self.conn:close() end)
        self.conn = nil
    end
end

function Handle:cached(key)
    local value = self.cache[key]
    if value == nil then return nil end
    if value == false then return false end
    return value
end

function Handle:remember(key, value)
    if self.count >= MAX_CACHE then
        self.cache = {}
        self.count = 0
    end
    self.cache[key] = value or false
    self.count = self.count + 1
    return value
end

function Handle:query(kind, key)
    local statement = self.statements[kind]
    if not statement then return nil, "statement unavailable" end
    local ok, rows = pcall(function()
        statement:reset():clearbind():bind(key)
        return statement:step()
    end)
    if not ok then return nil, rows end
    if not rows then return nil end
    local result = row_result(rows)
    if not result then return nil, "invalid label row" end
    return result
end

function Handle:lookup(surface)
    if self.closed or type(surface) ~= "string" then return nil end
    local key = surface:gsub("\194\160", " "):gsub("%s+", " ")
        :gsub("^", ""):gsub(" $", ""):gsub("\226\128\153", "'")
    key = key:gsub("[A-Z]", string.lower)
    if key == "" or #key > 512 then return nil end
    local cached = self:cached(key)
    if cached ~= nil then return cached or nil end
    local result, err = self:query("lookup", key)
    if err then
        self:logError("lookup failed", err)
        return nil, err
    end
    return self:remember(key, result)
end

local function meta_value(conn, key)
    local statement = conn:prepare("SELECT value FROM meta WHERE key = ?1 LIMIT 1;")
    local ok, rows = pcall(function()
        statement:reset():clearbind():bind(key)
        return statement:step()
    end)
    local value = ok and rows and rows[1]
    pcall(function() statement:close() end)
    return value
end

function WordLabels.open(plugin_root, override)
    local path = override or (os.getenv and os.getenv("LEXIREAD_WORD_LABELS"))
    if not path or path == "" then
        if type(plugin_root) ~= "string" or plugin_root == "" then
            logger.warn("LexiRead word labels: plugin root unavailable")
            return nil, "plugin root unavailable"
        end
        path = plugin_root .. "/lexiread-word-labels.db"
    end
    local file = io.open(path, "rb")
    if not file then
        logger.warn("LexiRead word labels: file missing", path)
        return nil, "file missing"
    end
    file:close()
    local ok, conn = pcall(SQ3.open, path)
    if not ok or not conn then
        logger.warn("LexiRead word labels: cannot open", path, tostring(conn))
        return nil, "cannot open"
    end
    local handle = setmetatable({
        conn = conn, path = path, statements = {}, cache = {}, count = 0,
        closed = false, logged = false,
    }, Handle)
    local setup_ok, err = pcall(function()
        conn:exec("PRAGMA query_only = ON;")
        local schema = meta_value(conn, "schema")
        local version = meta_value(conn, "version")
        if tonumber(schema) ~= WordLabels.SCHEMA_VERSION
            or tonumber(version) ~= WordLabels.SCHEMA_VERSION then
            error("unsupported schema/version " .. tostring(schema) .. "/" .. tostring(version))
        end
        for name, sql in pairs({ lookup = LOOKUP_SQL }) do
            local statement = conn:prepare(sql)
            if not statement then error("cannot prepare " .. name) end
            handle.statements[name] = statement
        end
    end)
    if not setup_ok then
        handle:logError("schema validation failed", err)
        handle:close()
        return nil, "schema"
    end
    return handle
end

return WordLabels