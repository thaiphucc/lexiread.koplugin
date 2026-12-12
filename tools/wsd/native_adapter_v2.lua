-- Native v2 adapter. It shares the pure v2 dispatcher with the batch runner.
--
-- Entry points:
--   Adapter.create(options) -> adapter (also callable as legacy score_function)
--   adapter:score_page(rows, scope, config) -> rows, stats
--
-- The page entry enforces the captured full-page baseline ordinal BEFORE
-- lookup, context extraction or scoring. A replacement is emitted only when
-- the caller supplies renderer-derived fit evidence; byte checks alone fail
-- closed. The synthetic page test injects its own fit oracle, which is not
-- evidence of physical renderer parity.
local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local Dispatch
do
    local source = debug.getinfo(1, "S").source
    local root = source and source:sub(1, 1) == "@" and source:sub(2):match("^(.*)[/\\]tools[/\\]wsd[/\\]")
    if root then
        package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path
    end
    Dispatch = require("tools/wsd/dispatch_v2")
end

local Adapter = {}

local function scope_identity(scope)
    assert(type(scope) == "table", "A native page scope is required")
    assert(scope.document ~= nil and scope.page ~= nil and scope.layout ~= nil,
        "native scope needs document, page and layout")
    return tostring(scope.document) .. "\0" .. tostring(scope.page) .. "\0" .. tostring(scope.layout)
end

local function scalar_identity(value)
    local kind = type(value)
    if kind ~= "string" and kind ~= "number" and kind ~= "boolean" then return nil end
    return kind .. ":" .. tostring(value)
end

local function identity_value(value, seen)
    local kind = type(value)
    if kind == "string" or kind == "number" or kind == "boolean" then
        return scalar_identity(value)
    end
    if kind ~= "table" then return kind .. ":" .. tostring(value) end
    seen = seen or {}
    if seen[value] then return "cycle" end
    seen[value] = true
    local parts = {}
    for key, nested in pairs(value) do
        parts[#parts + 1] = identity_value(key, seen) .. "=" .. identity_value(nested, seen)
    end
    seen[value] = nil
    table.sort(parts)
    return "{" .. table.concat(parts, ",") .. "}"
end

local function config_identity(config)
    local parts = {}
    for key, value in pairs(config or {}) do
        local encoded = scalar_identity(value)
        if type(key) ~= "string" or not encoded then return nil end
        parts[#parts + 1] = #key .. ":" .. key .. #encoded .. ":" .. encoded
    end
    table.sort(parts)
    return table.concat(parts, "\0")
end

local function copy_row(row)
    local result = {}
    for key, value in pairs(row) do
        if key == "scores" and type(value) == "table" then
            local nested = {}
            for nested_key, nested_value in pairs(value) do nested[nested_key] = nested_value end
            result[key] = nested
        elseif key == "ranking" and type(value) == "table" then
            local nested = {}
            for index, entry in ipairs(value) do
                if type(entry) == "table" then
                    local copy_entry = {}
                    for entry_key, entry_value in pairs(entry) do copy_entry[entry_key] = entry_value end
                    nested[index] = copy_entry
                else
                    nested[index] = entry
                end
            end
            result[key] = nested
        else
            result[key] = value
        end
    end
    return result
end

local function scalar_value(row, config, key)
    local value = row[key]
    if value == nil then value = config[key] end
    return value
end

local function build_case(row, config)
    config = config or {}
    local ordinal = row.baseline_ordinal
    if ordinal == nil then ordinal = config.baseline_ordinal end
    local baseline = row.baseline_gloss
    if baseline == nil then baseline = config.baseline_gloss end
    local page = row.page
    if page == nil then page = config.page end
    local eligible = row.cap_eligible
    if eligible == nil then eligible = config.cap_eligible end
    return {
        candidate_id = row.candidate_id or config.candidate_id,
        page = page,
        baseline_ordinal = ordinal,
        cap_eligible = eligible,
        surface = row.surface or config.surface,
        lemma = row.lemma or config.lemma,
        sentence = row.sentence or row.context or config.sentence or config.context,
        target_byte = row.target_byte or config.target_byte,
        baseline_gloss = baseline,
        locator = row.locator,
        fit_result = row.fit_result,
        method = row.method or config.method,
        policy = row.policy or config.policy,
        window_tokens = scalar_value(row, config, "window_tokens"),
        max_bytes = scalar_value(row, config, "max_bytes"),
        k1 = scalar_value(row, config, "k1"),
        b = scalar_value(row, config, "b"),
    }
end

local function verify_pin(path, expected, label)
    assert(type(expected) == "string" and expected ~= "",
        (label or "artifact") .. " SHA-256 pin is required when loading a file")
    Dispatch.verify_artifact(path, expected, label)
end

function Adapter.create(options)
    options = options or {}
    local data = options.inventory or options.data
    local weights = options.weights
    if options.weights_path then
        verify_pin(options.weights_path, options.weights_sha256, "weights")
        weights = Dispatch.load_weights(options.weights_path, {
            schema = options.weights_schema or Dispatch.SCHEMA_WEIGHTS,
            inventory_id = options.inventory_id,
            weights_id = options.weights_id,
            sha256 = options.weights_sha256,
        })
    end
    if not data then
        assert(options.inventory_path, "native adapter requires an inventory or inventory_path")
        verify_pin(options.inventory_path, options.inventory_sha256, "inventory")
        data = Dispatch.load_inventory(options.inventory_path, {
            schema = options.inventory_schema or Dispatch.SCHEMA_INVENTORY,
            inventory_id = options.inventory_id,
            sha256 = options.inventory_sha256,
            runtime_stopwords = options.check_runtime_stopwords ~= false,
        })
    end
    assert(type(weights) == "table", "native adapter requires weights")
    weights = Dispatch.prepare_weights(weights, {
        inventory_id = options.inventory_id,
        weights_id = options.weights_id,
    })
    if options.inventory_id and data.inventory_id ~= options.inventory_id then
        error(("inventory_id mismatch: expected %s, got %s")
            :format(tostring(options.inventory_id), tostring(data.inventory_id)))
    end
    Dispatch.bind_artifacts(data, weights)
    local signature_weights = options.signature_weights
    if options.signature_weights_path then
        verify_pin(options.signature_weights_path, options.signature_weights_sha256,
            "signature weights")
        signature_weights = Dispatch.load_weights(options.signature_weights_path, {
            schema = options.weights_schema or Dispatch.SCHEMA_WEIGHTS,
            inventory_id = options.inventory_id,
            weights_id = options.signature_weights_id,
            sha256 = options.signature_weights_sha256,
        })
    end
    if signature_weights then
        signature_weights = Dispatch.prepare_weights(signature_weights, {
            inventory_id = options.inventory_id,
        })
        Dispatch.bind_artifacts(data, signature_weights)
    end

    local dispatch = options.dispatch or Dispatch
    local method = options.method or "weighted_lesk"
    local policy = options.policy or "confidence"
    local thresholds = options.thresholds or { min_score = 0, min_margin = 0 }
    local limits = {
        max_scores_per_page = options.max_scores_per_page
            or (options.limits and options.limits.max_scores_per_page),
        max_hint_bytes = options.max_hint_bytes
            or (options.limits and options.limits.max_hint_bytes),
        max_width = options.max_width or (options.limits and options.limits.max_width),
    }
    -- A real renderer oracle is required before a replacement may be marked
    -- painted. `fit_oracle(row, text)` / `measure(text, row)` may supply it.
    local fit_basis = options.fit_basis
        or (options.measure and "native_measure")
        or (options.fit_oracle and "fit_oracle")
        or (options.fit_result ~= nil and "explicit")
        or "none"
    local scorer_options = {
        signature_weights = signature_weights,
        phrases = options.phrases,
        bm25 = options.bm25,
        pos = options.pos,
        average_length = options.average_length,
    }
    local scorers = options.scorers or dispatch.scorers(data, weights, scorer_options)

    local adapter = {
        data = data,
        weights = weights,
        method = method,
        policy = policy,
        thresholds = thresholds,
        limits = limits,
        fit_basis = fit_basis,
        scorers = scorers,
        stats = {
            lookups = 0,
            context_extractions = 0,
            token_extractions = 0,
            prepared_contexts = 0,
            context_reuses = 0,
            score_calls = 0,
            admitted = 0,
            overflow = 0,
            cache_hits = 0,
            cache_misses = 0,
            fallbacks = {},
        },
    }
    local contexts = setmetatable({}, { __mode = "k" })
    local scope_key
    local result_cache, prepared_cache = {}, {}

    -- Resolve the effective context once per occurrence and share it with
    -- preparation, token extraction and cache keys.
    local function effective_config(row, config)
        local merged = {}
        if type(config) == "table" then
            for key, value in pairs(config) do
                if type(value) == "string" or type(value) == "number" or type(value) == "boolean" then
                    merged[key] = value
                end
            end
        end
        for _, key in ipairs({ "window_tokens", "max_bytes", "k1", "b" }) do
            if row[key] ~= nil then merged[key] = row[key] end
        end
        if merged.surface == nil then merged.surface = row.surface end
        if merged.window_tokens == nil then merged.window_tokens = options.window_tokens or Dispatch.WINDOW_TOKENS end
        if merged.max_bytes == nil then merged.max_bytes = options.max_bytes or Dispatch.MAX_BYTES end
        merged.surface = row.surface or merged.surface
        return merged
    end

    local function content_for(entry, prepared, scalar_config)
        local by_key = contexts[prepared]
        if not by_key then
            by_key = {}
            contexts[prepared] = by_key
        end
        local key = table.concat({
            entry.key,
            tostring(scalar_config.window_tokens),
            tostring(scalar_config.surface or ""),
            tostring(scalar_config.max_bytes),
        }, "\0")
        local content = by_key[key]
        if not content then
            content = Tokens.content(prepared, entry.key, scalar_config)
            adapter.stats.context_extractions = adapter.stats.context_extractions + 1
            adapter.stats.token_extractions = adapter.stats.token_extractions + 1
            by_key[key] = content
        end
        return content
    end

    local function fit_spec_for(row)
        if options.fit_oracle then
            -- The renderer callback is authoritative for this candidate.
            return function(text) return options.fit_oracle(row, text) end
        end
        if options.measure then
            return function(text) return options.measure(text, row) end
        end
        if options.fit_result ~= nil then return options.fit_result end
        if row.fit_result ~= nil then return row.fit_result end
        return nil
    end

    local function fit_cache_identity(row)
        -- The adapter's oracle/measure is stable for its lifetime; use a
        -- per-instance token rather than a printable function address.
        if options.fit_oracle then return "oracle:" .. tostring(fit_cache_identity) end
        if options.measure then return "measure:" .. tostring(fit_cache_identity) end
        if options.fit_result ~= nil then return "adapter:" .. identity_value(options.fit_result) end
        if row.fit_result ~= nil then return "row:" .. identity_value(row.fit_result) end
        return "none"
    end

    local function make_ctx(row, scalar_config, policy_override)
        return {
            data = data,
            scorers = scorers,
            method = row.method or method,
            policy = policy_override or row.policy or policy,
            thresholds = row.thresholds or thresholds,
            limits = limits,
            config = scalar_config,
            fit_basis = fit_basis,
            fit_result = fit_spec_for(row),
        }
    end

    local function record(row)
        local reason = row.fallback_reason
        if reason then
            adapter.stats.fallbacks[reason] = (adapter.stats.fallbacks[reason] or 0) + 1
        end
        return row
    end

    -- Legacy observer contract. `case` is optional and explicit.
    local function score_function(entry, prepared, config, case)
        config = config or {}
        local row = case or build_case(config, config)
        if row.baseline_ordinal == nil then row.baseline_ordinal = 1 end
        if row.baseline_gloss == nil then row.baseline_gloss = "" end
        row.method = row.method or config.method or method
        row.policy = row.policy or config.policy or policy
        local scalar_config = effective_config(row, config)
        local ctx = make_ctx(row, scalar_config)
        local admitted = dispatch.admit(row, limits)
        if not admitted then
            adapter.stats.overflow = adapter.stats.overflow + 1
            return record(dispatch.fallback(row, "overflow", "overflow", {
                method = ctx.method, policy = ctx.policy, fit_basis = fit_basis,
            }))
        end
        if type(prepared) ~= "table" then
            return record(dispatch.fallback(row, "no_context", "no_context", {
                method = ctx.method, policy = ctx.policy, fit_basis = fit_basis,
            }))
        end
        local content = content_for(entry, prepared, scalar_config)
        adapter.stats.score_calls = adapter.stats.score_calls + 1
        return record(dispatch.run_prepared(ctx, row, entry, prepared, content))
    end

    local function result_key(row, scalar_config)
        return table.concat({
            tostring(row.candidate_id),
            tostring(row.lemma),
            tostring(row.surface),
            tostring(row.locator),
            tostring(row.target_byte),
            row.sentence or "",
            tostring(row.baseline_ordinal),
            tostring(row.baseline_gloss),
            tostring(row.cap_eligible),
            tostring(row.method or method),
            tostring(row.policy or policy),
            tostring(scalar_config and config_identity(scalar_config) or ""),
            fit_cache_identity(row),
        }, "\0")
    end

    local function score_page(self, rows, scope, config)
        if type(self) ~= "table" or self ~= adapter then
            config = scope
            scope = rows
            rows = self
        end
        assert(type(rows) == "table", "score_page needs candidate rows")
        config = config or {}
        local identity = scope_identity(scope)
        if identity ~= scope_key then
            scope_key = identity
            result_cache, prepared_cache = {}, {}
        end
        local results = {}
        for index, source in ipairs(rows) do
            local row = build_case(source, config)
            row.page = row.page or scope.page
            if row.baseline_ordinal == nil then
                error("baseline_ordinal is required for native admission: " .. tostring(row.candidate_id))
            end
            if row.baseline_gloss == nil then row.baseline_gloss = "" end
            row.candidate_lemma = nil
            row.method = source.method or config.method or method
            row.policy = source.policy or config.policy or policy
            local scalar_config = effective_config(row, config)
            local cache_id = result_key(row, scalar_config)
            local cached = options.cache_results ~= false and result_cache[cache_id]
            if cached then
                local copy_row = copy_row(cached)
                copy_row.cached = true
                adapter.stats.cache_hits = adapter.stats.cache_hits + 1
                results[index] = copy_row
            else
                adapter.stats.cache_misses = adapter.stats.cache_misses + 1
                local result
                local admitted = dispatch.admit(row, limits)
                if not admitted then
                    adapter.stats.overflow = adapter.stats.overflow + 1
                    result = dispatch.fallback(row, "overflow", "overflow", {
                        method = row.method, policy = row.policy, fit_basis = fit_basis,
                        page = scope.page,
                    })
                else
                    adapter.stats.admitted = adapter.stats.admitted + 1
                    adapter.stats.lookups = adapter.stats.lookups + 1
                    local entry, canonical = dispatch.lookup_entry(data, row.surface, row.lemma)
                    if not entry then
                        result = dispatch.fallback(row, "no_senses", "no_lemma", {
                            method = row.method, policy = row.policy, fit_basis = fit_basis,
                            page = scope.page,
                        })
                    else
                        row.candidate_lemma = canonical
                        local prepared_key = table.concat({
                            tostring(scalar_config.max_bytes),
                            tostring(row.target_byte),
                            row.sentence or "",
                        }, "\0")
                        local prepared = prepared_cache[prepared_key]
                        if prepared then
                            adapter.stats.context_reuses = adapter.stats.context_reuses + 1
                        else
                            prepared = Lesk.prepare(row.sentence, row.target_byte, scalar_config)
                            adapter.stats.context_extractions = adapter.stats.context_extractions + 1
                            adapter.stats.prepared_contexts = adapter.stats.prepared_contexts + 1
                            prepared_cache[prepared_key] = prepared
                        end
                        -- Do not re-enter admission/accounting here.
                        local content = content_for(entry, prepared, scalar_config)
                        adapter.stats.score_calls = adapter.stats.score_calls + 1
                        local ctx = make_ctx(row, scalar_config)
                        result = record(dispatch.run_prepared(ctx, row, entry, prepared, content))
                        result.candidate_lemma = row.candidate_lemma
                    end
                end
                result.cached = false
                result.candidate_id = row.candidate_id
                result.page = row.page
                if options.cache_results ~= false then result_cache[cache_id] = copy_row(result) end
                results[index] = result
            end
        end
        local overflow = 0
        for _, result in ipairs(results) do
            if result.fallback_reason == "overflow" then overflow = overflow + 1 end
        end
        return results, {
            scope = identity,
            considered = #results - overflow,
            overflow = overflow,
            admitted = adapter.stats.admitted,
            lookups = adapter.stats.lookups,
            context_extractions = adapter.stats.context_extractions,
            token_extractions = adapter.stats.token_extractions,
            prepared_contexts = adapter.stats.prepared_contexts,
            score_calls = adapter.stats.score_calls,
            cache_hits = adapter.stats.cache_hits,
            cache_misses = adapter.stats.cache_misses,
        }
    end

    adapter.score_page = function(self, rows, scope, config)
        if type(self) ~= "table" or self ~= adapter then
            config = scope
            scope = rows
            rows = self
        end
        return score_page(adapter, rows, scope, config)
    end
    adapter.dispatch_rows = function(rows, scope, config)
        return score_page(adapter, rows, scope, config)
    end
    adapter.score_function = score_function
    adapter.create_score_function = function() return score_function end
    adapter.content_for = content_for
    adapter.context_cache = contexts
    adapter.reset = function()
        contexts = setmetatable({}, { __mode = "k" })
        adapter.context_cache = contexts
        scope_key = nil
        result_cache, prepared_cache = {}, {}
    end
    adapter.stats_for = function()
        local fallbacks = {}
        for reason, count in pairs(adapter.stats.fallbacks) do fallbacks[reason] = count end
        return {
            lookups = adapter.stats.lookups,
            context_extractions = adapter.stats.context_extractions,
            token_extractions = adapter.stats.token_extractions,
            prepared_contexts = adapter.stats.prepared_contexts,
            score_calls = adapter.stats.score_calls,
            admitted = adapter.stats.admitted,
            overflow = adapter.stats.overflow,
            cache_hits = adapter.stats.cache_hits,
            cache_misses = adapter.stats.cache_misses,
            fallbacks = fallbacks,
        }
    end

    return setmetatable(adapter, {
        __call = function(_, entry, prepared, config, case)
            return score_function(entry, prepared, config, case)
        end,
        __index = adapter,
    })
end

Adapter.new = Adapter.create

return Adapter