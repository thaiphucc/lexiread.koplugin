local Data = require("lexiread/lesk_data")
local Lesk = require("lexiread/lesk")

local Observer = {}
Observer.__index = Observer

function Observer.new(options)
    options = options or {}
    return setmetatable({
        data = options.data or Data,
        score_function = options.score_function or Lesk.select_prepared,
        max_per_page = options.max_per_page or 12,
        cache_results = options.cache_results ~= false,
        scope_key = nil, result_cache = {}, prepared_cache = {},
        stats = {
            page_changes = 0, computed = 0, prepared_contexts = 0,
            reused_contexts = 0, cache_hits = 0, overflow = 0,
        },
    }, Observer)
end

local function scopeIdentity(scope)
    assert(type(scope) == "table", "A Lesk page scope is required")
    assert(scope.document ~= nil and scope.page ~= nil and scope.layout ~= nil,
        "Lesk scope needs document, page and layout")
    return tostring(scope.document) .. "\0" .. tostring(scope.page) .. "\0" .. tostring(scope.layout)
end

local function cachedCopy(result)
    local copy = {}
    for key, value in pairs(result) do copy[key] = value end
    copy.cached = true
    return copy
end

local function configIdentity(config)
    local parts = {}
    for key, value in pairs(config) do
        local kind = type(value)
        if type(key) ~= "string" or (kind ~= "string" and kind ~= "number" and kind ~= "boolean") then
            return nil
        end
        local text = tostring(value)
        parts[#parts + 1] = #key .. ":" .. key .. kind .. #text .. ":" .. text
    end
    table.sort(parts)
    return table.concat(parts, "\0")
end

function Observer:score_page(candidates, scope, config)
    local identity = scopeIdentity(scope)
    if identity ~= self.scope_key then
        self.scope_key = identity
        self.result_cache = {}
        self.prepared_cache = {}
        self.stats.page_changes = self.stats.page_changes + 1
    end
    local results = {}
    local considered = math.min(#candidates, self.max_per_page)
    local overflow = #candidates - considered
    self.stats.overflow = self.stats.overflow + overflow
    config = config or {}
    local config_id = configIdentity(config)
    for index = 1, considered do
        local row = candidates[index]
        local cache_key = table.concat({
            tostring(row.candidate_id), tostring(row.lemma), tostring(row.surface),
            tostring(row.locator), tostring(row.target_byte), row.sentence or "", config_id or "",
        }, "\0")
        local cached = self.cache_results and config_id ~= nil and self.result_cache[cache_key]
        if cached then
            results[index] = cachedCopy(cached)
            self.stats.cache_hits = self.stats.cache_hits + 1
        else
            local entry = Lesk.lookup(self.data, row.surface, row.lemma)
            local result
            if not entry then
                result = Lesk.select_prepared(nil,
                    { status = "ready", window_text = row.sentence or "", truncated = false }, config)
            else
                local prepared_key = tostring(config.max_bytes or 512) .. "\0"
                    .. tostring(row.target_byte) .. "\0" .. (row.sentence or "")
                local prepared = self.prepared_cache[prepared_key]
                if prepared then
                    self.stats.reused_contexts = self.stats.reused_contexts + 1
                else
                    prepared = Lesk.prepare(row.sentence, row.target_byte, config)
                    self.prepared_cache[prepared_key] = prepared
                    self.stats.prepared_contexts = self.stats.prepared_contexts + 1
                end
                result = self.score_function(entry, prepared, config)
            end
            result.cached = false
            result.candidate_id = row.candidate_id
            self.stats.computed = self.stats.computed + 1
            if self.cache_results and config_id ~= nil then self.result_cache[cache_key] = result end
            results[index] = result
        end
    end
    return results, {
        considered = considered, overflow = overflow, scope = identity,
        prepared_contexts = self.stats.prepared_contexts,
        reused_contexts = self.stats.reused_contexts, computed = self.stats.computed,
    }
end

function Observer:reset()
    self.scope_key = nil
    self.result_cache = {}
    self.prepared_cache = {}
end

return Observer
