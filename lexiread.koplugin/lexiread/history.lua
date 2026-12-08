local Words = require("lexiread/words")

local History = {}
History.MAX_BYTES = 8 * 1024 * 1024

local escapes = {
    ['"'] = '"', ["\\"] = "\\", ["\n"] = "\n", ["\r"] = "\n",
    a = "\a", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t", v = "\v",
}

-- Read KOReader's dump.lua serialization as data, including its append-only
-- LookupHistoryEntry records. Recognize only the syntax that dump.lua writes.
function History.parse(input)
    if #input > History.MAX_BYTES then error("History exceeds the supported size") end
    local pos = 1
    local function fail()
        error("Unsupported dictionary history at byte " .. pos, 0)
    end
    local function whitespace()
        while true do
            pos = input:match("^%s*()", pos)
            if input:sub(pos, pos + 1) ~= "--" then return end
            local ending = input:find("\n", pos + 2, true)
            pos = ending and ending + 1 or #input + 1
        end
    end
    local function accept(token)
        whitespace()
        if input:sub(pos, pos + #token - 1) ~= token then return false end
        pos = pos + #token
        return true
    end
    local function expect(token)
        if not accept(token) then fail() end
    end
    local function readString()
        local parts = {}
        while true do
            local at = input:find('["\\\r\n]', pos)
            if not at then fail() end
            parts[#parts + 1] = input:sub(pos, at - 1)
            local char = input:sub(at, at)
            pos = at + 1
            if char == '"' then return table.concat(parts) end
            if char ~= "\\" then fail() end
            local decimal = input:match("^%d%d?%d?", pos)
            if decimal then
                local byte = tonumber(decimal)
                if byte > 255 then fail() end
                parts[#parts + 1] = string.char(byte)
                pos = pos + #decimal
            else
                local escaped = input:sub(pos, pos)
                if not escapes[escaped] then fail() end
                parts[#parts + 1] = escapes[escaped]
                pos = pos + ((escaped == "\r" and input:sub(pos + 1, pos + 1) == "\n") and 2 or 1)
            end
        end
    end
    local readValue
    local function readTable(depth)
        local value = {}
        while not accept("}") do
            expect("[")
            local key = readValue(depth)
            if type(key) ~= "number" and type(key) ~= "string" then fail() end
            expect("]")
            expect("=")
            value[key] = readValue(depth)
            if not accept(",") then
                expect("}")
                break
            end
        end
        return value
    end
    readValue = function(depth)
        if depth >= 6 then fail() end
        if accept("{") then return readTable(depth + 1) end
        if accept('"') then return readString() end
        if accept("nil") then return nil end
        if accept("true") then return true end
        if accept("false") then return false end
        local token = input:match("^[%+%-%.%deE]+", pos)
        local value = token and tonumber(token)
        if not value or value ~= value or math.abs(value) == math.huge then fail() end
        pos = pos + #token
        return value
    end

    local records = {}
    whitespace()
    while pos <= #input do
        expect("LookupHistoryEntry")
        expect("{")
        local entry = readTable(1)
        if entry.index == "lookup_history" then
            if entry.data == nil then
                records = {}
            elseif type(entry.data) == "table" then
                local key, value = next(entry.data)
                if key and next(entry.data, key) == nil then
                    records[key] = value
                else
                    records = entry.data
                end
            else
                fail()
            end
        elseif entry.index == nil then
            records = entry.lookup_history or {}
            if type(records) ~= "table" then fail() end
        end
        whitespace()
    end

    local indices = {}
    for index, _ in pairs(records) do
        if type(index) ~= "number" or index < 1 or index % 1 ~= 0 then fail() end
        indices[#indices + 1] = index
    end
    table.sort(indices)
    local entries = {}
    for _, index in ipairs(indices) do
        local record = records[index]
        if type(record) ~= "table" or type(record.word) ~= "string" or type(record.time) ~= "number"
            or record.time < 0 or record.time > 253402300799 or record.time % 1 ~= 0 then
            fail()
        end
        entries[#entries + 1] = { word = record.word, time = record.time, title = Words.clean(record.book_title) }
    end
    return entries
end

return History
