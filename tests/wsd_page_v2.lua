-- Synthetic matched baseline/variant page benchmark for WSD v2.
--
-- The baseline painted frame is built first. The captured full-page ordinal,
-- not a sampled array index, decides the 12-occurrence scoring cap. The real
-- shared Task 6 dispatcher is required: this suite fails if it cannot load.
--
-- This is a synthetic dispatcher/page-accounting suite. Its fit oracle is a
-- test double, not the production renderer. Real KOReader placement/paint is
-- measured only by the separate native render probe, and never claimed here.
local root = assert(arg and arg[1], "pass the LexiRead repository path")
package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path

local CAP = 12
local DOCUMENT = "synthetic-book"
local PAGE = 7
local LAYOUT = "28/175/430x620"
local POLICIES = { "confidence", "top_score" }
local AB_TRIALS = 8
local MIN_WARM = 200
local WEIGHTS_ID = "synthetic-page-weights-v2"
local GENERATION_SOURCE = "synthetic-lexical-generation-v2"

local clock
do
    local ok, socket = pcall(require, "socket")
    if ok and type(socket) == "table" and type(socket.gettime) == "function" then
        clock = function() return socket.gettime() * 1000 end
    else
        clock = function() return os.clock() * 1000 end
    end
end
local function now() return clock() end

local load_started = now()
local Adapter = assert(dofile(root .. "/tools/wsd/native_adapter_v2.lua"),
    "shared native_adapter_v2.lua is required for page parity")
local MODULE_LOAD_MS = now() - load_started
local Dispatch = require("tools/wsd/dispatch_v2")
local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")

local RUNTIME_NORMALIZER
do
    local ok, value = pcall(Dispatch.runtime_normalizer_sha256)
    RUNTIME_NORMALIZER = ok and value or nil
end
assert(type(RUNTIME_NORMALIZER) == "string" and #RUNTIME_NORMALIZER == 64,
    "the shared runtime normalizer identity is required")

local active_meter
local current_inventory
collectgarbage("collect")
local MODULE_HEAP_KIB = collectgarbage("count")

local function stable_id(ordinal, surface)
    return table.concat({ DOCUMENT, tostring(PAGE), tostring(ordinal), surface }, ":")
end

local function build_inventory()
    local entries = {}
    local generic = {
        "money", "shore", "deposit", "water", "account", "finance",
        "stream", "interest", "current", "loan", "wave", "credit",
        "river",
    }
    for _, lemma in ipairs(generic) do
        entries[lemma] = { key = lemma, senses = {
            { id = lemma .. "-a", gloss = lemma .. " alpha gloss",
              signature = { lemma .. "cue" } },
            { id = lemma .. "-b", gloss = lemma .. " beta gloss",
              signature = { "unusedcue" } },
        } }
    end
    entries.bank = { key = "bank", senses = {
        { id = "bank-finance", gloss = "finance gloss", signature = { "bankcue" } },
        { id = "bank-river", gloss = "river gloss", signature = { "rivercue" } },
    } }
    entries.tie = { key = "tie", senses = {
        { id = "tie-a", gloss = "tie alpha", signature = { "tiecue" } },
        { id = "tie-b", gloss = "tie beta", signature = { "tiecue" } },
    } }
    entries.zero = { key = "zero", senses = {
        { id = "zero-a", gloss = "zero alpha", signature = { "zerocue" } },
        { id = "zero-b", gloss = "zero beta", signature = { "othercue" } },
    } }
    entries.fitbank = { key = "fitbank", senses = {
        { id = "fit-long", gloss = "unused", signature = { "fitbankcue" } },
    } }
    entries.neighbor = { key = "neighbor", senses = {
        { id = "neighbor-same", gloss = "neighbor default",
          signature = { "neighborcue" } },
    } }
    return {
        schema = Dispatch.SCHEMA_INVENTORY,
        inventory_id = "synthetic-page-v2",
        normalizer_sha256 = RUNTIME_NORMALIZER,
        generation_source_sha256 = GENERATION_SOURCE,
        entries = entries,
    }
end

local function weights_for_inventory(inventory_id, weights_id, terms)
    local values = {}
    for _, term in ipairs(terms or {}) do
        values[term] = 1
        values[term .. "cue"] = 1
    end
    return {
        schema = Dispatch.SCHEMA_WEIGHTS,
        inventory_id = inventory_id,
        weights_id = weights_id,
        normalizer_sha256 = RUNTIME_NORMALIZER,
        generation_source_sha256 = GENERATION_SOURCE,
        document_count = 100,
        fallback_weight = 1,
        values = values,
        get = function(term) return values[term] or 1 end,
    }
end

local function new_weights()
    return weights_for_inventory("synthetic-page-v2", WEIGHTS_ID, {
        "bankcue", "rivercue", "tiecue", "zerocue", "othercue",
        "fitbankcue", "neighborcue",
        "money", "shore", "deposit", "water", "account", "finance",
        "stream", "interest", "current", "loan", "wave", "credit", "river",
    })
end

local function make_row(ordinal, lemma, sentence, baseline, locator)
    local id = stable_id(ordinal, lemma)
    return {
        candidate_id = id,
        occurrence_id = id,
        document = DOCUMENT,
        page = PAGE,
        layout = LAYOUT,
        lemma = lemma,
        surface = lemma,
        baseline_ordinal = ordinal,
        ordinal = ordinal,
        cap_eligible = ordinal <= CAP,
        baseline_gloss = baseline,
        gloss = baseline,
        baseline_painted = true,
        painted = true,
        sentence = sentence,
        context = sentence,
        target_byte = 5,
        locator = locator or ("/body/p/text()." .. tostring((ordinal - 1) * 4)),
        end_locator = "/body/p/text()." .. tostring((ordinal - 1) * 4 + #lemma),
    }
end

local function build_rows()
    local rows = {}
    local specs = {
        { "bank", "The bank bankcue row 1." },
        { "bank", "The bank rivercue row 2." },
        { "river", "The river rivercue row 3." },
        { "money", "The money moneycue row 4." },
        { "shore", "The shore shorecue row 5." },
        { "deposit", "The deposit depositcue row 6." },
        { "water", "The water watercue row 7." },
        { "account", "The account accountcue row 8." },
        { "finance", "The finance financecue row 9." },
        { "stream", "The stream streamcue row 10." },
        { "tie", "The tie tiecue row 11." },
        { "zero", "The zero absent row 12." },
        { "bank", "The bank bankcue row 13." },
        { "loan", "The loan loancue row 14." },
        { "wave", "The wave wavecue row 15." },
        { "credit", "The credit creditcue row 16." },
    }
    for ordinal, spec in ipairs(specs) do
        rows[ordinal] = make_row(ordinal, spec[1], spec[2],
            string.format("default %s %d", spec[1], ordinal))
    end
    return rows
end

local function baseline_ids(rows)
    local ids = {}
    for index, row in ipairs(rows) do ids[index] = row.candidate_id end
    return ids
end

local function inventory_count(inventory)
    local count = 0
    for _ in pairs(inventory.entries) do count = count + 1 end
    return count
end

-- Injected store fixture for the portable suite. Reads and writes are
-- observed; the native probe uses the real LexiRead store instead.
local function memory_store(rows, initial)
    local counts = {}
    for _, row in ipairs(rows) do counts[row.surface] = initial or 3 end
    local store = { counts = counts, reads = 0, writes = 0 }
    function store:getWord(key)
        self.reads = self.reads + 1
        local value = self.counts[key]
        if value == nil then return nil end
        return { key = key, lookup_count = value }
    end
    function store:setLookupCount(key, value)
        self.writes = self.writes + 1
        self.counts[key] = value
    end
    function store:snapshot()
        local copy = {}
        for key, value in pairs(self.counts) do copy[key] = value end
        return copy
    end
    return store
end

local function counts_equal(left, right)
    for key, value in pairs(left) do
        if right[key] ~= value then return false end
    end
    for key in pairs(right) do
        if left[key] == nil then return false end
    end
    return true
end

local function new_adapter(policy, fit_oracle, weights)
    local options = {
        inventory = current_inventory,
        weights = weights or new_weights(),
        method = "simplified_lesk",
        policy = policy,
        thresholds = { min_score = 1, min_margin = 0 },
        max_scores_per_page = CAP,
        max_hint_bytes = 160,
        cache_results = true,
    }
    if fit_oracle then
        options.fit_oracle = function(row, text)
            local meter = active_meter
            if not meter then return fit_oracle(row, text) end
            local started = now()
            local result = fit_oracle(row, text)
            meter.render_fit_ms = meter.render_fit_ms + (now() - started)
            meter.fit_calls = meter.fit_calls + 1
            return result
        end
    end
    local adapter = Adapter.create(options)
    -- Time the real scorer and record actual scorer invocations. The current
    -- score ID is set by the run_prepared wrapper below.
    for name, scorer in pairs(adapter.scorers) do
        adapter.scorers[name] = function(...)
            local meter = active_meter
            if not meter then return scorer(...) end
            if meter.current_score_id then
                meter.score_call_ids[#meter.score_call_ids + 1] = meter.current_score_id
                meter.current_score_id = nil
            end
            local started = now()
            local result = scorer(...)
            meter.scoring_ms = meter.scoring_ms + (now() - started)
            meter.scoring_calls = meter.scoring_calls + 1
            return result
        end
    end
    return adapter
end

local function measure(adapter, rows, scope, config)
    local meter = {
        context_ms = 0, scoring_ms = 0, render_fit_ms = 0,
        prepare_calls = 0, content_calls = 0, scoring_calls = 0, fit_calls = 0,
        prepare_texts = {}, score_call_ids = {},
    }
    local previous_meter = active_meter
    active_meter = meter
    local original_prepare, original_content = Lesk.prepare, Tokens.content
    local original_run_prepared = Dispatch.run_prepared
    Dispatch.run_prepared = function(ctx, case, ...)
        local previous_score_id = meter.current_score_id
        meter.current_score_id = case.candidate_id
        local ok, result = pcall(original_run_prepared, ctx, case, ...)
        meter.current_score_id = previous_score_id
        if not ok then error(result) end
        return result
    end
    Lesk.prepare = function(text, ...)
        meter.prepare_calls = meter.prepare_calls + 1
        meter.prepare_texts[#meter.prepare_texts + 1] = text
        local started = now()
        local result = original_prepare(text, ...)
        meter.context_ms = meter.context_ms + (now() - started)
        return result
    end
    Tokens.content = function(...)
        meter.content_calls = meter.content_calls + 1
        local started = now()
        local result = original_content(...)
        meter.context_ms = meter.context_ms + (now() - started)
        return result
    end
    local before_stats = adapter.stats_for()
    local started = now()
    local ok, results, stats = pcall(adapter.score_page, adapter, rows, scope, config)
    local elapsed = now() - started
    Dispatch.run_prepared = original_run_prepared
    Lesk.prepare, Tokens.content = original_prepare, original_content
    active_meter = previous_meter
    if not ok then error(results) end
    meter.page_work_ms = elapsed
    meter.stats_before = before_stats
    meter.stats_after = stats
    return results, stats, meter
end

local function assert_id_list(actual, expected, label)
    assert(#actual == #expected, label .. ": count differs")
    for index = 1, #expected do
        assert(actual[index] == expected[index],
            string.format("%s: position %d has %s, expected %s", label,
                index, tostring(actual[index]), tostring(expected[index])))
    end
end

local function painted_ids(rows)
    return Dispatch.painted_ids(rows)
end

local function assert_baseline_paint(rows, results, label)
    assert(Dispatch.same_painted_ids(rows, results), label .. ": painted ID set changed")
    assert_id_list(painted_ids(results), baseline_ids(rows), label)
    for index, result in ipairs(results) do
        assert(result.painted == true, label .. ": baseline paint lost at " .. tostring(index))
        assert(type(result.emitted_gloss) == "string" and result.emitted_gloss ~= "",
            label .. ": no emitted baseline/default gloss")
    end
end

local function copy_row(row)
    local result = {}
    for key, value in pairs(row) do result[key] = value end
    return result
end

local function actual_scored_ids(rows, meter)
    assert(meter and type(meter.score_call_ids) == "table",
        "actual score calls must be observed, not inferred")
    local by_id = {}
    for _, row in ipairs(rows) do by_id[row.candidate_id] = true end
    local ids = {}
    for _, candidate_id in ipairs(meter.score_call_ids) do
        assert(by_id[candidate_id], "score call outside the measured input")
        ids[#ids + 1] = candidate_id
    end
    return ids
end

local function run_policy_checks(policy, fixture)
    local rows = fixture.rows
    local store = fixture.store
    local scope = { document = DOCUMENT, page = PAGE, layout = LAYOUT }
    local config = {
        max_scores_per_page = CAP, window_tokens = 10, max_bytes = 512,
        min_score = 1, min_margin = 0,
    }
    local before_counts = store:snapshot()
    local reads_before = store.reads
    local adapter = new_adapter(policy, function() return true end)
    local results, stats, meter = measure(adapter, rows, scope, config)

    -- Real cap before lookup/prepare/scoring, and exact painted-ID parity.
    assert(stats.lookups == 12, policy .. ": only 12 rows may reach lookup")
    assert(stats.score_calls == 12, policy .. ": only 12 rows may reach scoring")
    assert(stats.overflow == 4, policy .. ": four full-page ordinals must overflow")
    assert(meter.prepare_calls == 12, policy .. ": context extraction ran for overflow rows")
    for _, text in ipairs(meter.prepare_texts) do
        for ordinal = 13, 16 do
            assert(not text:find("row " .. ordinal, 1, true),
                policy .. ": overflow context was extracted for ordinal " .. ordinal)
        end
    end
    assert_baseline_paint(rows, results, policy)
    local scored_ids = actual_scored_ids(rows, meter)
    assert(#scored_ids == 12, policy .. ": actual score IDs differ from score calls")
    assert_id_list(scored_ids, {
        rows[1].candidate_id, rows[2].candidate_id, rows[3].candidate_id,
        rows[4].candidate_id, rows[5].candidate_id, rows[6].candidate_id,
        rows[7].candidate_id, rows[8].candidate_id, rows[9].candidate_id,
        rows[10].candidate_id, rows[11].candidate_id, rows[12].candidate_id,
    }, policy .. " scored IDs")
    for index, result in ipairs(results) do
        assert(result.baseline_ordinal == index)
        if index <= CAP then
            assert(result.fallback_reason ~= "overflow", policy .. ": eligible row overflowed")
        else
            assert(result.status == "overflow", policy .. ": wrong overflow status")
            assert(result.fallback_reason == "overflow", policy .. ": wrong overflow reason")
            assert(result.emitted_gloss == rows[index].baseline_gloss,
                policy .. ": overflow did not retain baseline")
            assert(result.changed == false, policy .. ": overflow changed the gloss")
        end
    end

    -- Two occurrences of one lemma keep distinct occurrences and contexts.
    assert(rows[1].lemma == rows[2].lemma and rows[1].lemma == "bank")
    assert(rows[1].candidate_id ~= rows[2].candidate_id)
    assert(rows[1].sentence ~= rows[2].sentence)
    assert(results[1].candidate_id ~= results[2].candidate_id)
    assert(results[1].emitted_gloss == "finance gloss")
    assert(results[2].emitted_gloss == "river gloss")

    -- The policies intentionally differ on zero/tied evidence.
    if policy == "confidence" then
        assert(results[11].fallback_reason == "tie")
        assert(results[11].emitted_gloss == rows[11].baseline_gloss)
        assert(results[12].fallback_reason == "weak_signal")
        assert(results[12].emitted_gloss == rows[12].baseline_gloss)
    else
        assert(results[11].status == "selected" and results[11].sense_id == "tie-a")
        assert(results[11].emitted_gloss == "tie alpha")
        assert(results[12].status == "selected" and results[12].sense_id == "zero-a")
        assert(results[12].emitted_gloss == "zero alpha")
    end

    -- Same scope: every result, including cached overflow fallbacks, is a hit.
    local cached, cached_stats = measure(adapter, rows, scope, config)
    for index, result in ipairs(cached) do
        assert(result.cached == true, policy .. ": same-scope cache miss at " .. index)
    end
    assert(cached_stats.cache_hits == 16)
    assert(cached_stats.lookups == 12, policy .. ": cache hits repeated lookup")
    assert(cached_stats.score_calls == 12, policy .. ": cache hits repeated scoring")

    -- Each cache-key dimension is isolated against a freshly primed control
    -- adapter, so a key missing another dimension cannot hide behind a prior
    -- page/layout change.
    local changes = {
        { "page", { document = DOCUMENT, page = PAGE + 1, layout = LAYOUT } },
        { "layout", { document = DOCUMENT, page = PAGE, layout = "24/150/430x620" } },
        { "document", { document = "another-book", page = PAGE, layout = LAYOUT } },
    }
    for _, change in ipairs(changes) do
        local label, changed_scope = change[1], change[2]
        local isolated = new_adapter(policy, function() return true end)
        local control, control_stats = measure(isolated, rows, scope, config)
        assert(control[1].cached == false and control_stats.lookups == 12,
            policy .. ": control scope did not prime for " .. label)
        local changed, changed_stats = measure(isolated, rows, changed_scope, config)
        assert(changed[1].cached == false, policy .. ": changed " .. label .. " hit cache")
        assert(changed_stats.lookups == control_stats.lookups + 12,
            policy .. ": changed " .. label .. " did not recompute exactly one scope")
    end

    -- A lone sampled 13th occurrence keeps its original full-page ordinal.
    local lone_adapter = new_adapter(policy, function() return true end)
    local lone, lone_stats, lone_meter = measure(lone_adapter, { rows[13] }, scope, config)
    assert(#lone == 1 and lone[1].fallback_reason == "overflow")
    assert(lone[1].emitted_gloss == rows[13].baseline_gloss)
    assert(lone_stats.lookups == 0 and lone_stats.score_calls == 0
        and lone_stats.context_extractions == 0 and lone_stats.overflow == 1)
    assert(lone_meter.prepare_calls == 0, "lone overflow occurrence reached context extraction")

    -- Invalid target bytes fall back safely without changing paint.
    local invalid = copy_row(rows[1])
    invalid.candidate_id = "synthetic-invalid-target"
    invalid.target_byte = 0
    local invalid_adapter = new_adapter(policy, function() return true end)
    local invalid_results = measure(invalid_adapter, { invalid }, scope, config)
    assert(invalid_results[1].fallback_reason == "no_context")
    assert(invalid_results[1].emitted_gloss == invalid.baseline_gloss)
    assert(invalid_results[1].painted == true)
    assert(invalid_results[1].changed == false)

    -- A rejected longer replacement retains the baseline and cannot displace
    -- the neighboring painted occurrence.
    local fit_rows = {
        make_row(1, "fitbank", "The fitbank fitbankcue row 1.", "short", "/fit/1"),
        make_row(2, "neighbor", "The neighbor neighborcue row 2.",
            "neighbor default", "/fit/2"),
    }
    fit_rows[1].candidate_id = "fit-target"
    fit_rows[2].candidate_id = "fit-neighbor"
    local long = "a much longer replacement gloss that cannot fit beside the neighboring hint"
    local fit_inventory = {
        schema = Dispatch.SCHEMA_INVENTORY,
        inventory_id = "synthetic-page-v2-fit",
        normalizer_sha256 = RUNTIME_NORMALIZER,
        generation_source_sha256 = GENERATION_SOURCE,
        entries = {
            fitbank = { key = "fitbank", senses = {
                { id = "fit-long", gloss = long, signature = { "fitbankcue" } },
            } },
            neighbor = { key = "neighbor", senses = {
                { id = "neighbor-same", gloss = "neighbor default",
                  signature = { "neighborcue" } },
            } },
        },
    }
    local fit_weights = weights_for_inventory("synthetic-page-v2-fit",
        "synthetic-page-fit-weights-v2", { "fitbankcue", "neighborcue" })
    local saved_inventory = current_inventory
    current_inventory = fit_inventory
    local fit_adapter = new_adapter(policy,
        function(row) return row.candidate_id ~= "fit-target" end, fit_weights)
    current_inventory = saved_inventory
    local fit_results = measure(fit_adapter, fit_rows, scope, config)
    assert(fit_results[1].status == "unfit")
    assert(fit_results[1].fallback_reason == "fit")
    assert(fit_results[1].fit_reason == "fit")
    assert(fit_results[1].fit_evidence == true)
    assert(fit_results[1].emitted_gloss == "short")
    assert(fit_results[1].candidate_gloss == long)
    assert(fit_results[1].painted == true)
    assert(fit_results[2].emitted_gloss == "neighbor default")
    assert(fit_results[2].fallback_reason == "same_gloss")
    assert_baseline_paint(fit_rows, fit_results, policy .. " fit")

    -- Without any fit oracle, a replacement must fail closed. The current
    -- dispatcher records fit_reason=fit for missing evidence; an explicitly
    -- supplied but unbound fit table is the distinct unbound case.
    current_inventory = fit_inventory
    local no_oracle_adapter = new_adapter(policy, nil, fit_weights)
    current_inventory = saved_inventory
    local no_oracle_results = measure(no_oracle_adapter, { fit_rows[1] }, scope, config)
    assert(no_oracle_results[1].fallback_reason == "fit")
    assert(no_oracle_results[1].emitted_gloss == "short")
    assert(no_oracle_results[1].fit_evidence == false)
    assert(no_oracle_results[1].fit_reason == "fit"
        or no_oracle_results[1].fit_reason == "fit_evidence_unbound"
        or no_oracle_results[1].fit_reason == "fit_evidence_missing",
        "missing fit oracle must fail closed")
    local unbound = Dispatch.emit({
        status = "selected", sense_id = "fit-long", gloss = long,
    }, "short", { fit_result = {} })
    assert(unbound.fallback_reason == "fit"
        and unbound.fit_reason == "fit_evidence_unbound"
        and unbound.emitted_gloss == "short",
        "unbound fit evidence must be explicit and fail closed")

    -- The shared dispatcher is inventory/weights based and has no store
    -- handle. Probe the injected store explicitly before and after all
    -- dispatches: observation must not mutate lookup counts, and the probe
    -- itself must actually read the counter.
    local store_before = store:snapshot()
    local probe_reads = 0
    for key in pairs(store_before) do
        local row = store:getWord(key)
        assert(row and row.lookup_count == store_before[key], policy .. ": store read changed")
        probe_reads = probe_reads + 1
    end
    assert(probe_reads > 0 and store.reads - reads_before == probe_reads,
        policy .. ": store lookup counters were never read")
    assert(store.writes == 0, policy .. ": observation wrote lookup state")
    local after_counts = store:snapshot()
    assert(counts_equal(before_counts, after_counts) and counts_equal(store_before, after_counts),
        policy .. ": observation changed store lookup counts")
    return { results = results, stats = stats, cold = meter, scored_ids = scored_ids }
end

local function run_synthetic(rows, store, inventory)
    local before = store:snapshot()
    local checks = {}
    for _, policy in ipairs(POLICIES) do
        current_inventory = build_inventory()
        checks[policy] = run_policy_checks(policy, { rows = rows, store = store })
        assert(counts_equal(before, store:snapshot()),
            policy .. ": automatic observation changed store lookup counts")
    end
    -- Do not retain per-result arrays, stats or meters for heap snapshots.
    local scored = {}
    for _, policy in ipairs(POLICIES) do scored[policy] = #checks[policy].scored_ids end
    return {
        rows = rows,
        ids = baseline_ids(rows),
        inventory = inventory,
        store = store,
        checks_summary = scored,
    }
end

local function baseline_surrogate(rows)
    local ids = {}
    for index, row in ipairs(rows) do
        ids[index] = row.candidate_id
        -- Common baseline work: resolve the baseline/default gloss exactly
        -- as the paint-time fallback must, without calling the dispatcher.
        assert(type(row.baseline_gloss) == "string" and row.baseline_gloss ~= "")
    end
    return ids
end

local function report_results(rows, dispatch_results, scored_ids)
    local scored = {}
    for _, candidate_id in ipairs(scored_ids) do scored[candidate_id] = true end
    local output = {}
    for index, row in ipairs(rows) do
        local result = dispatch_results[index]
        output[index] = {
            candidate_id = row.candidate_id,
            baseline_ordinal = row.baseline_ordinal,
            baseline_gloss = row.baseline_gloss,
            emitted_gloss = result.emitted_gloss,
            gloss = result.gloss,
            status = result.status,
            fallback_reason = result.fallback_reason,
            fit_reason = result.fit_reason,
            sense_id = result.sense_id,
            candidate_gloss = result.candidate_gloss,
            changed = result.changed,
            painted = result.painted,
            lemma = row.lemma,
            context_id = row.locator,
            score_call = scored[row.candidate_id] == true,
            fit_evidence = result.fit_evidence == true,
            fit_evidence_kind = result.fit_evidence == true
                and "synthetic_fit_oracle" or "none",
            fit_fallback = result.fallback_reason == "fit" and true or nil,
        }
    end
    return output
end

local function capture_first_use(policy, rows, inventory, store, fit_target)
    current_inventory = inventory
    local scope = { document = DOCUMENT, page = PAGE, layout = LAYOUT }
    local config = {
        max_scores_per_page = CAP, window_tokens = 10, max_bytes = 512,
        min_score = 1, min_margin = 0,
    }
    local started = now()
    local adapter = new_adapter(policy, function(row)
        return row.candidate_id ~= fit_target
    end)
    local results, stats, meter = measure(adapter, rows, scope, config)
    local preparation_ms = now() - started
    assert_baseline_paint(rows, results, policy .. " first use")
    local scored_ids = actual_scored_ids(rows, meter)
    return {
        preparation_ms = preparation_ms,
        context_ms = meter.context_ms,
        scoring_ms = meter.scoring_ms,
        render_fit_ms = meter.render_fit_ms,
        page_work_ms = meter.page_work_ms,
        stats = stats,
        scored_ids = scored_ids,
        score_call_count = #scored_ids,
        store_reads = store.reads,
    }
end

local function build_report(policy, fixture, cold)
    local rows = fixture.rows
    local scope = { document = DOCUMENT, page = PAGE, layout = LAYOUT }
    local config = {
        max_scores_per_page = CAP, window_tokens = 10, max_bytes = 512,
        min_score = 1, min_margin = 0,
    }
    current_inventory = fixture.inventory
    -- Keep the rejected fit candidate cap-eligible so it exercises the
    -- renderer/oracle fallback, not the ordinal overflow fallback.
    local fit_target = fixture.ids[2]
    local adapter = new_adapter(policy, function(row) return row.candidate_id ~= fit_target end)
    -- The first adapter/page use in this process was captured before any
    -- warm-up or policy checks. This adapter is the report's measured variant
    -- instance; warm trials below use it only after the cold evidence exists.
    local variant_results, variant_stats, variant_meter = measure(adapter, rows, scope, config)
    assert_baseline_paint(rows, variant_results, policy .. " report variant")
    local scored_ids = actual_scored_ids(rows, variant_meter)
    local actual_score_calls = #scored_ids
    -- The adapter's counter is cumulative for this adapter; actual_score_calls
    -- is the observed per-call count for this measured page.
    assert(actual_score_calls <= variant_stats.score_calls,
        "observed scorer calls cannot exceed adapter scoring entries")
    assert(#cold.scored_ids == actual_score_calls,
        "cold first-use scorer count differs from the measured variant")
    for index = 1, #cold.scored_ids do
        assert(cold.scored_ids[index] == scored_ids[index],
            "cold first-use scored IDs differ from the measured variant")
    end
    assert(cold.score_call_count == actual_score_calls,
        "cold first-use score-call count differs from the measured variant")

    local warm = {
        context_ms = {}, scoring_ms = {}, render_fit_ms = {},
        page_work_ms = {}, cache_hit_ms = {}, cache_miss_ms = {},
    }
    local warm_count = tonumber(os.getenv("LEXIREAD_WSD_PAGE_V2_WARM")) or MIN_WARM
    assert(warm_count >= MIN_WARM, "report warm rounds must be at least 200")
    for index = 1, warm_count do
        adapter:reset()
        local _, _, miss = measure(adapter, rows, scope, config)
        warm.context_ms[index] = miss.context_ms
        warm.scoring_ms[index] = miss.scoring_ms
        warm.render_fit_ms[index] = miss.render_fit_ms
        warm.page_work_ms[index] = miss.page_work_ms
        warm.cache_miss_ms[index] = miss.page_work_ms
        local hit_results, _, hit = measure(adapter, rows, scope, config)
        assert(hit_results[1].cached == true, policy .. ": repeated scope did not hit cache")
        warm.cache_hit_ms[index] = hit.page_work_ms
    end

    local trials = {}
    local function baseline_arm()
        local started = now()
        local ids = baseline_surrogate(rows)
        return ids, now() - started
    end
    for trial = 1, AB_TRIALS do
        adapter:reset()
        local baseline_ids_now, baseline_ms, variant_ids, variant_ms, meter
        local cache_hit_ms = 0
        local function variant_arm()
            local started = now()
            -- Same baseline work as the baseline arm, then the dispatcher.
            local ids = baseline_surrogate(rows)
            local measured_results, _, measured = measure(adapter, rows, scope, config)
            local painted = painted_ids(measured_results)
            assert_id_list(painted, ids, policy .. " variant common baseline")
            local elapsed = now() - started
            local hit_started = now()
            local hit_results = measure(adapter, rows, scope, config)
            cache_hit_ms = now() - hit_started
            assert(hit_results[1].cached == true, policy .. ": repeated scope did not hit cache")
            return painted, elapsed, measured
        end
        local order = trial % 2 == 0 and "AB" or "BA"
        if order == "AB" then
            baseline_ids_now, baseline_ms = baseline_arm()
            variant_ids, variant_ms, meter = variant_arm()
        else
            variant_ids, variant_ms, meter = variant_arm()
            baseline_ids_now, baseline_ms = baseline_arm()
        end
        assert_id_list(variant_ids, baseline_ids_now, policy .. " A/B painted IDs")
        trials[trial] = {
            trial = trial,
            order = order,
            baseline_painted_ids = baseline_ids_now,
            variant_painted_ids = variant_ids,
            baseline_paint_ms = baseline_ms,
            variant_paint_ms = variant_ms,
            context_ms = meter.context_ms,
            scoring_ms = meter.scoring_ms,
            render_fit_ms = meter.render_fit_ms,
            page_work_ms = variant_ms,
            cache_hit_ms = cache_hit_ms,
            cache_miss_ms = meter.page_work_ms,
            cache_hit = true,
            cache_hit_observed = true,
            cache_miss_observed = true,
            baseline_work = "baseline_surrogate",
            variant_work = "baseline_surrogate+dispatch",
        }
    end

    local fit_fallback_ids = {}
    for _, result in ipairs(variant_results) do
        if result.fallback_reason == "fit" then
            fit_fallback_ids[#fit_fallback_ids + 1] = result.candidate_id
        end
    end
    local ordinals, eligible_ids, overflow_ids = {}, {}, {}
    for _, row in ipairs(rows) do
        ordinals[row.candidate_id] = row.baseline_ordinal
        if row.baseline_ordinal <= CAP then
            eligible_ids[#eligible_ids + 1] = row.candidate_id
        else
            overflow_ids[#overflow_ids + 1] = row.candidate_id
        end
    end

    local measured_stats = {
        cache_hits = variant_stats.cache_hits,
        cache_misses = variant_stats.cache_misses,
        score_calls = actual_score_calls,
        prepared_contexts = variant_stats.prepared_contexts,
        context_reuses = variant_stats.context_reuses,
        overflow = variant_stats.overflow,
    }

    -- Logical retained input records present in BOTH heap snapshots:
    -- rows, their IDs, and inventory entries. This is a record count, not a
    -- claim about allocator object count.
    local common_objects = #rows + #fixture.ids + inventory_count(fixture.inventory)
    -- Logical harness records retained only in the variant snapshot. These
    -- are explicitly constructed benchmark records, not allocator objects.
    local harness_objects = #variant_results + #scored_ids + #eligible_ids
        + #overflow_ids + #fit_fallback_ids + warm_count * 6
        + #trials * 8 + 1
    local memory = {
        baseline_after_gc_kib = fixture.baseline_heap_kib,
        baseline_retained_objects = common_objects,
        variant_retained_objects = common_objects,
        input_objects = common_objects,
        input_object_unit = "logical fixture records (rows + ids + inventory entries)",
        harness_objects = harness_objects,
        harness_object_unit = "logical result/warm/trial records",
        module_heap_after_gc_kib = MODULE_HEAP_KIB,
        baseline_capture = "fixture inputs only; no adapter/results/warm/trials",
        variant_capture = "same fixture inputs plus adapter/results/warm/trials/report",
    }
    local report = {
        schema = "lexiread-wsd-page-benchmark-v2",
        status = "pass",
        environment = {
            kind = "desktop",
            host = "synthetic Lua host",
            runtime = _VERSION .. (jit and ("/" .. jit.version) or ""),
            physical = false,
            target_isa_parity = false,
            native_render = false,
            render_path = "synthetic_surrogate",
            measurement_evidence = "synthetic_dispatcher",
            fit_basis = "fit_oracle",
        },
        split = "synthetic",
        tuning = false,
        policy = policy,
        method = "simplified_lesk",
        config = {
            max_scores_per_page = CAP,
            page_trials = AB_TRIALS,
            scorer_warm = warm_count,
            min_score = 1,
            min_margin = 0,
        },
        workload = {
            id = "synthetic-page-v2",
            dense = true,
            measurement_scope = "shared dispatcher and synthetic fit oracle; no production render",
        },
        measurement = {
            baseline_paint = "same-input baseline surrogate in both A/B arms",
            render = "not measured; production overlay is unmodified",
            fit_basis = "synthetic fit oracle for dispatcher only; never renderer evidence",
            cache = "miss after reset, hit on repeated identical scope",
            warm = "warm dispatcher; miss after reset and hit on repeated scope",
            cold = "first adapter/page use in a fresh process",
            scored_ids = "actual scorer invocations, not ordinal-derived IDs",
        },
        resources = {
            module_load_ms = MODULE_LOAD_MS,
            first_preparation_ms = cold.preparation_ms,
            cold_measurement = "first_adapter_and_page_use_after_module_load",
            baseline_heap_after_gc_kib = fixture.baseline_heap_kib,
            module_heap_after_gc_kib = MODULE_HEAP_KIB,
            baseline_retained_objects = common_objects,
            variant_retained_objects = common_objects,
            input_objects = common_objects,
            input_object_unit = "logical fixture records (rows + ids + inventory entries)",
            harness_objects = harness_objects,
            harness_object_unit = "logical result/warm/trial records",
            baseline_capture = "fixture inputs only; no adapter/results/warm/trials",
            variant_capture = "same fixture inputs plus adapter/results/warm/trials/report",
        },
        pages = {
            {
                document = DOCUMENT,
                page = PAGE,
                layout = LAYOUT,
                baseline_painted_ids = fixture.ids,
                variant_painted_ids = fixture.ids,
                baseline_ordinals = ordinals,
                candidates = #rows,
                baseline_painted = #rows,
                eligible_ids = eligible_ids,
                scored_ids = scored_ids,
                expected_score_calls = math.min(#eligible_ids, CAP),
                actual_score_calls = actual_score_calls,
                cold_scored_ids = cold.scored_ids,
                overflow = #overflow_ids,
                overflow_fallback_ids = overflow_ids,
                fit_fallback_ids = fit_fallback_ids,
                dense = true,
                render_evidence = "synthetic_surrogate",
                cold = {
                    preparation_ms = cold.preparation_ms,
                    context_ms = cold.context_ms,
                    scoring_ms = cold.scoring_ms,
                    render_fit_ms = cold.render_fit_ms,
                    page_work_ms = cold.page_work_ms,
                },
                warm = warm,
                cache = {
                    hits = adapter.stats.cache_hits,
                    misses = adapter.stats.cache_misses,
                    scope = "all adapter row requests across initial, warm and paired trials",
                },
                cold_cache = {
                    hits = cold.stats.cache_hits,
                    misses = cold.stats.cache_misses,
                },
                trials = trials,
                memory = memory,
                observer_stats = {
                    page_changes = 1,
                    computed = actual_score_calls,
                    prepared_contexts = measured_stats.prepared_contexts,
                    reused_contexts = measured_stats.context_reuses or 0,
                    cache_hits = measured_stats.cache_hits,
                    overflow = measured_stats.overflow,
                },
            },
        },
        results = report_results(rows, variant_results, scored_ids),
    }
    -- The baseline snapshot above contains only the fixture inputs. This
    -- variant snapshot is taken while the adapter, result cache, warm arrays,
    -- trials and report table are all still live; module load is separate.
    collectgarbage("collect")
    local variant_heap_kib = collectgarbage("count")
    local harness_added_kib = math.max(0, variant_heap_kib - fixture.baseline_heap_kib)
    fixture.variant_heap_kib = variant_heap_kib
    fixture.harness_added_kib = harness_added_kib
    fixture.harness_heap_kib = variant_heap_kib
    memory.variant_after_gc_kib = variant_heap_kib
    memory.harness_added_kib = harness_added_kib
    memory.harness_after_gc_kib = harness_added_kib
    memory.harness_heap_after_gc_kib = variant_heap_kib
    report.resources.variant_heap_after_gc_kib = variant_heap_kib
    report.resources.harness_added_kib = harness_added_kib
    report.resources.harness_after_gc_kib = harness_added_kib
    report.resources.harness_heap_after_gc_kib = variant_heap_kib
    return report
end

local report_policy = os.getenv("LEXIREAD_WSD_PAGE_V2_POLICY")
local report_directory = os.getenv("LEXIREAD_WSD_PAGE_V2_REPORTS")
if report_policy and report_policy ~= "" then
    assert(report_policy == "confidence" or report_policy == "top_score",
        "unknown report policy: " .. tostring(report_policy))
    assert(report_directory and report_directory ~= "",
        "LEXIREAD_WSD_PAGE_V2_REPORTS is required with LEXIREAD_WSD_PAGE_V2_POLICY")
    local rows = build_rows()
    local inventory = build_inventory()
    local store = memory_store(rows)
    local fixture = {
        rows = rows, ids = baseline_ids(rows), inventory = inventory,
        store = store,
    }
    -- Matched baseline: fixture inputs only, before the first adapter/page
    -- use. The variant snapshot below retains the same fixture objects plus
    -- the explicitly counted harness records. Module load is separate.
    collectgarbage("collect")
    fixture.baseline_heap_kib = collectgarbage("count")
    local cold = capture_first_use(report_policy, rows, inventory, store, fixture.ids[2])
    local report = build_report(report_policy, fixture, cold)
    local json = require("json")
    local path = string.format("%s/%s.json", report_directory, report_policy)
    local file = assert(io.open(path, "wb"), "cannot write report: " .. path)
    file:write(json.encode(report), "\n")
    file:close()
    print("WSD PAGE V2 REPORT", report_policy, path)
else
    local rows = build_rows()
    local inventory = build_inventory()
    local store = memory_store(rows)
    local fixture = run_synthetic(rows, store, inventory)
    assert(fixture.checks_summary.confidence == 12
        and fixture.checks_summary.top_score == 12)
    print("WSD PAGE V2 SYNTHETIC PASS", #rows, CAP, #rows - CAP,
        table.concat(POLICIES, ","), string.format("module_load_ms=%.3f", MODULE_LOAD_MS))
end