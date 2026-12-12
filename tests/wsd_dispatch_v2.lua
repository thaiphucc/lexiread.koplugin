-- Portable synthetic tests for the shared v2 dispatcher and native adapter.
-- No private books, labels, final data or fixed 32-lemma inventory.
local root = assert(arg and arg[1], "pass the LexiRead repository path")
package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path

local Dispatch = dofile(root .. "/tools/wsd/dispatch_v2.lua")
local Adapter = dofile(root .. "/tools/wsd/native_adapter_v2.lua")
local RuntimeData = require("lexiread/lesk_data")

local function sense(id, gloss, signature)
    return { id = id, gloss = gloss, signature = signature }
end

local runtime_normalizer = Dispatch.runtime_normalizer_sha256()
local data = {
    inventory_id = "synthetic-inventory-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
    entries = {
    zephyr = { key = "zephyr", senses = {
        sense("zephyr-breeze", "a gentle breeze", { "gentle", "breeze", "west", "wind" }),
        sense("zephyr-west", "the west wind", { "west", "wind" }),
    } },
    tielemma = { key = "tielemma", senses = {
        sense("tie-b", "beta gloss", { "absent" }),
        sense("tie-a", "alpha gloss", { "absent" }),
    } },
    longlemma = { key = "longlemma", senses = {
        sense("long-a", string.rep("a very long replacement gloss ", 8), { "river" }),
        sense("long-b", "short alternative", { "money" }),
    } },
} }
assert(RuntimeData.entries.zephyr == nil, "synthetic lemma must exist only in the new inventory")

local weight_values = {
    gentle = 1, breeze = 1, west = 1, wind = 1, river = 1, money = 1, absent = 1,
}
local weights = {
    schema = Dispatch.SCHEMA_WEIGHTS,
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
    document_count = 1,
    fallback_weight = 1,
    values = weight_values,
}
function weights.get(term)
    local value = weight_values[term]
    if value == nil then return 1 end
    return value
end

local bound_weights = Dispatch.prepare_weights(weights, {
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
})
local scorers = Dispatch.scorers(data, bound_weights)
local thresholds = { min_score = 1, min_margin = 1 }

local function case(overrides)
    local value = {
        candidate_id = "zephyr-1",
        lemma = "zephyr",
        surface = "zephyr",
        sentence = "A zephyr carries a gentle breeze from the west wind",
        target_byte = assert(("A zephyr carries a gentle breeze from the west wind"):find("zephyr", 1, true)),
        baseline_gloss = "default zephyr",
        baseline_ordinal = 1,
        cap_eligible = true,
        page = 1,
        locator = "p1",
    }
    for key, item in pairs(overrides or {}) do value[key] = item end
    return value
end

local function batch_run(policy, occurrence, fit_result)
    if fit_result == nil then fit_result = function() return true end end
    return Dispatch.run_case({
        data = data,
        scorers = scorers,
        method = "weighted_lesk",
        policy = policy,
        thresholds = thresholds,
        limits = { max_scores_per_page = 12 },
        config = { window_tokens = 10, max_bytes = 512 },
        fit_basis = "synthetic_oracle",
        fit_result = fit_result,
    }, occurrence)
end

local function native_adapter(policy, options)
    options = options or {}
    options.inventory = data
    options.weights = bound_weights
    options.method = "weighted_lesk"
    options.policy = policy
    options.thresholds = thresholds
    return Adapter.create(options)
end

-- Known-answer SHA-256 checks, including bytes in all four word positions.
local function sha_file(text, name)
    local path = os.tmpname()
    local handle = assert(io.open(path, "wb"))
    handle:write(text)
    handle:close()
    local digest = Dispatch.sha256_file(path)
    os.remove(path)
    return digest
end
assert(sha_file("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    "SHA-256 abc vector")
assert(sha_file("hello world") == "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9",
    "SHA-256 hello vector")
local binary = string.char(0, 1, 2, 3, 4, 5, 6, 7, 127, 128, 129, 254, 255)
assert(sha_file(binary) == "96bcdef60f97c671130f1a1761c52d45acea7ef2ff1875b9c9733f3f0963ad60",
    "SHA-256 binary word packing vector")

-- Raw rankings are scores first; policy selection happens once in dispatch.
local raw = scorers.weighted_lesk(
    require("lexiread/wsd/tokens").content(
        require("lexiread/lesk").prepare(case().sentence, case().target_byte), "zephyr", {}),
    data.entries.zephyr)
assert(raw.status == "scored", "raw scorer status")
assert(raw.ranking[1].sense_id == "zephyr-breeze", "raw score order")
assert(raw.ranking[1].score > raw.ranking[2].score, "raw scores are not thresholded")

local default = batch_run("default", case())
assert(default.status == "baseline" and default.fallback_reason == "baseline", "default policy keeps baseline")
assert(default.gloss == "default zephyr" and default.emitted_gloss == "default zephyr", "default emitted gloss")
assert(default.changed == false and default.painted == true, "default paints baseline")

local confidence = batch_run("confidence", case())
assert(confidence.status == "selected" and confidence.sense_id == "zephyr-breeze", "confidence selects raw top")
assert(confidence.emitted_gloss == "a gentle breeze", "confidence actual gloss")
assert(confidence.changed == true, "confidence replacement marked")

local top = batch_run("top", case())
assert(top.status == "selected" and top.sense_id == confidence.sense_id, "top agrees on clear raw evidence")

-- Zero-score tie: top deterministically selects; confidence falls back.
local function bound_fit(candidate)
    return { [candidate] = true }
end

local tie_case = case({
    candidate_id = "tie-1", lemma = "tielemma", surface = "tielemma",
    sentence = "A tielemma has no matching cues",
    target_byte = assert(("A tielemma has no matching cues"):find("tielemma", 1, true)),
    baseline_gloss = "default tie",
})
local tie_raw = scorers.simplified_lesk(
    require("lexiread/wsd/tokens").content(
        require("lexiread/lesk").prepare(tie_case.sentence, tie_case.target_byte), "tielemma", {}),
    data.entries.tielemma)
assert(tie_raw.ranking[1].score == 0 and tie_raw.ranking[2].score == 0, "zero tie fixture")
assert(tie_raw.ranking[1].sense_id == "tie-a", "tie ranking is deterministic by sense_id")
local tie_top = batch_run("top", tie_case)
assert(tie_top.status == "selected" and tie_top.sense_id == "tie-a", "top selects a zero-score tie")
assert(tie_top.emitted_gloss == "alpha gloss", "zero score still emits candidate")
local tie_confidence = batch_run("confidence", tie_case)
assert(tie_confidence.status == "weak_signal" and tie_confidence.fallback_reason == "weak_signal",
    "confidence rejects the zero score")
assert(tie_confidence.emitted_gloss == "default tie", "confidence fallback keeps baseline")
local direct_tie = Dispatch.select("top", {
    { sense_id = "tie-b", gloss = "beta", score = 2 },
    { sense_id = "tie-a", gloss = "alpha", score = 2 },
})
assert(direct_tie.sense_id == "tie-a", "top resolves a positive tie by smallest sense_id")
local direct_tie_conf = Dispatch.select("confidence", {
    { sense_id = "tie-a", gloss = "alpha", score = 2 },
    { sense_id = "tie-b", gloss = "beta", score = 2 },
}, thresholds)
assert(direct_tie_conf.status == "tie" and direct_tie_conf.fallback_reason == "tie",
    "confidence reports the exact tie")

-- Explicit no-candidate and invalid-score fallbacks.
local no_candidates = Dispatch.select("top", {})
assert(no_candidates.status == "no_senses" and no_candidates.fallback_reason == "no_senses",
    "empty ranking falls back explicitly")
local missing = batch_run("top", case({ lemma = "notintheinventory", surface = "notintheinventory" }))
assert(missing.status == "no_senses" and missing.fallback_reason == "no_lemma", "missing lemma reason")
assert(missing.emitted_gloss == "default zephyr", "missing lemma keeps baseline")
assert(missing.candidate_lemma == nil, "missing lemma emits no candidate_lemma")
local nan = 0 / 0
local invalid = Dispatch.select("top", { { sense_id = "x", gloss = "x", score = nan } })
assert(invalid.status == "invalid_scores" and invalid.fallback_reason == "invalid_scores", "NaN rejected")
local unsorted = Dispatch.select("top", {
    { sense_id = "a", gloss = "a", score = 1 },
    { sense_id = "b", gloss = "b", score = 2 },
})
assert(unsorted.status == "invalid_scores", "unsorted ranking rejected")
local duplicate = Dispatch.select("top", {
    { sense_id = "a", gloss = "a", score = 1 },
    { sense_id = "a", gloss = "a2", score = 1 },
})
assert(duplicate.status == "invalid_scores", "duplicate sense_id rejected")

-- Full-page ordinal 13 skips lookup, preparation and scoring entirely.
local overflow_calls = 0
local overflow_scorers = setmetatable({
    weighted_lesk = function() overflow_calls = overflow_calls + 1 return { status = "scored", ranking = {} } end,
}, { __index = scorers })
local overflow = Dispatch.run_case({
    data = data,
    scorers = overflow_scorers,
    method = "weighted_lesk",
    policy = "top",
    thresholds = thresholds,
    limits = { max_scores_per_page = 12 },
    config = { window_tokens = 10, max_bytes = 512 },
    fit_basis = "bytes",
}, case({
    candidate_id = "zephyr-13",
    baseline_ordinal = 13,
    cap_eligible = false,
    sentence = "",
    target_byte = 0,
}))
assert(overflow.status == "overflow" and overflow.fallback_reason == "overflow", "13th occurrence overflows")
assert(overflow.emitted_gloss == "default zephyr" and overflow.changed == false, "overflow keeps baseline")
assert(overflow_calls == 0, "overflow must not reach the scorer")
assert(overflow.candidate_lemma == nil, "overflow emits no candidate_lemma")
local mismatch_ok = pcall(Dispatch.admit, case({ baseline_ordinal = 13, cap_eligible = true }), {})
assert(not mismatch_ok, "ordinal/cap_eligible disagreement must abort")
local lone = Dispatch.run_case({
    data = data, scorers = scorers, method = "weighted_lesk", policy = "top",
    thresholds = thresholds, limits = { max_scores_per_page = 12 },
    config = {}, fit_basis = "bytes",
}, case({ candidate_id = "lone-13", baseline_ordinal = 13, cap_eligible = false }))
assert(lone.fallback_reason == "overflow", "a sampled lone 13th occurrence stays overflow")
assert(lone.candidate_lemma == nil, "lone overflow emits no candidate_lemma")

-- A successful lookup is retained even when context extraction fails; the
-- canonical field never comes from the input surface or lemma.
local retained = Dispatch.run_case({
    data = data, scorers = scorers, method = "weighted_lesk", policy = "top",
    thresholds = thresholds, limits = { max_scores_per_page = 12 },
    config = {}, fit_basis = "bytes",
}, case({
    candidate_id = "no-context", lemma = "zephyr", surface = "Zephyrs",
    sentence = "A zephyr carries a gentle breeze", target_byte = 0,
    baseline_ordinal = 5, cap_eligible = true,
}))
assert(retained.fallback_reason == "no_context", "invalid target byte falls back explicitly")
assert(retained.candidate_lemma == "zephyr", "successful lookup keeps canonical lemma without context")

-- Fit: an unfit long candidate retains the baseline and cannot remove a
-- neighboring painted occurrence.
local long_case = case({
    candidate_id = "long-1", lemma = "longlemma", surface = "longlemma",
    sentence = "The longlemma sits by the river",
    target_byte = assert(("The longlemma sits by the river"):find("longlemma", 1, true)),
    baseline_gloss = "short default",
})
local long_top = batch_run("top", long_case)
assert(long_top.status == "unfit" and long_top.fallback_reason == "fit", "overlong candidate rejected")
assert(long_top.fit_fallback == true and long_top.emitted_gloss == "short default", "fit fallback retains baseline")
assert(long_top.candidate_gloss ~= long_top.emitted_gloss, "rejected candidate recorded")
local baseline_rows = {
    Dispatch.fallback(long_case, "baseline", "baseline", {}),
    Dispatch.fallback(case({ candidate_id = "neighbor", baseline_gloss = "neighbor hint" }), "baseline", "baseline", {}),
}
local painted_rows = {
    long_top,
    Dispatch.emit({ status = "selected", sense_id = "neighbor", gloss = "neighbor hint" },
        "neighbor hint", { max_hint_bytes = 160 }),
}
painted_rows[2].candidate_id = "neighbor"
assert(Dispatch.same_painted_ids(baseline_rows, painted_rows), "fit fallback cannot displace a neighbor")
assert(#Dispatch.painted_ids(painted_rows) == 2, "both baseline hints remain painted")

local explicit_outcome = { status = "selected", sense_id = "zephyr-breeze", gloss = "a gentle breeze" }
local explicit_reject = Dispatch.emit(explicit_outcome, "default zephyr", {
    fit_result = { ["a gentle breeze"] = false },
})
assert(explicit_reject.fallback_reason == "fit" and explicit_reject.emitted_gloss == "default zephyr",
    "explicit unfit result is accepted")
local explicit_accept = Dispatch.emit(explicit_outcome, "default zephyr", {
    fit_result = { ["a gentle breeze"] = true },
})
assert(explicit_accept.status == "selected" and explicit_accept.emitted_gloss == "a gentle breeze",
    "explicit fit result permits replacement")
assert(explicit_accept.fit_evidence == true, "renderer fit evidence recorded")
local numeric_width = Dispatch.emit(explicit_outcome, "default zephyr", {
    max_width = 20, fit_result = 10,
})
assert(numeric_width.status == "unfit"
    and numeric_width.fit_reason == "fit_evidence_unbound",
    "numeric width is not candidate-bound fit evidence")
local measured = Dispatch.emit(explicit_outcome, "default zephyr", {
    fit_result = function(text) return #text <= 20 end,
})
assert(measured.status == "selected" and measured.emitted_gloss == "a gentle breeze", "fit function accepted")
local missing_fit = Dispatch.emit(explicit_outcome, "default zephyr", {})
assert(missing_fit.status == "unfit" and missing_fit.fallback_reason == "fit", "missing fit evidence fails closed")
assert(missing_fit.fit_reason == "fit" and missing_fit.emitted_gloss == "default zephyr",
    "missing fit evidence retains baseline")
assert(missing_fit.fit_evidence == false, "missing fit evidence explicitly recorded")

-- Caller-supplied inventory/weights, including a new lemma.
local temporary = {}
local inventory_path = os.tmpname()
local stopword_parts = {}
for _, word in ipairs(RuntimeData.stopwords) do stopword_parts[#stopword_parts + 1] = string.format("%q", word) end
local inventory_source = table.concat({
    "return { schema = ", string.format("%q", Dispatch.SCHEMA_INVENTORY),
    ", inventory_id = \"synthetic-inventory-v2\",",
    " aliases = { children = \"child\", zephyrs = \"zephyr\" },",
    " normalizer_sha256 = ", string.format("%q", runtime_normalizer),
    ", generation_source_sha256 = \"synthetic-lexical-source\",",
    " stopwords = {",
    table.concat(stopword_parts, ","),
    "}, entries = { zephyr = { key = \"zephyr\", senses = {",
    "{ id = \"zephyr-breeze\", gloss = \"a gentle breeze\", signature = { \"gentle\", \"breeze\", \"west\", \"wind\" } },",
    "{ id = \"zephyr-west\", gloss = \"the west wind\", signature = { \"west\", \"wind\" } },",
    "} },",
    " child = { key = \"child\", senses = {",
    "{ id = \"child-sense\", gloss = \"young person\", signature = { \"young\" } },",
    "} },",
    "} }",
})
local file = assert(io.open(inventory_path, "wb"))
file:write(inventory_source)
file:close()
temporary[#temporary + 1] = inventory_path
local loaded_inventory = Dispatch.load_inventory(inventory_path, {
    schema = Dispatch.SCHEMA_INVENTORY,
    inventory_id = "synthetic-inventory-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
    runtime_stopwords = true,
})
assert(loaded_inventory.entries.zephyr and not RuntimeData.entries.zephyr,
    "new lemma loaded from caller inventory")
local weights_path = os.tmpname()
file = assert(io.open(weights_path, "wb"))
file:write(("return { schema = %q, inventory_id = %q, weights_id = %q,"
    .. " normalizer_sha256 = %q, generation_source_sha256 = %q,"
    .. " document_count = 1, fallback_weight = 1,"
    .. " values = { gentle = 1, breeze = 1, west = 1, wind = 1 } }")
    :format(Dispatch.SCHEMA_WEIGHTS, "synthetic-inventory-v2", "synthetic-weights-v2",
        runtime_normalizer, "synthetic-lexical-source"))
file:close()
temporary[#temporary + 1] = weights_path
local loaded_weights = Dispatch.load_weights(weights_path, {
    schema = Dispatch.SCHEMA_WEIGHTS,
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
})
local mismatched_artifacts = pcall(Adapter.create, {
    inventory = loaded_inventory,
    weights = {
        schema = Dispatch.SCHEMA_WEIGHTS,
        inventory_id = "some-other-inventory",
        weights_id = "other-weights",
        normalizer_sha256 = runtime_normalizer,
        generation_source_sha256 = "synthetic-lexical-source",
        document_count = 1,
        fallback_weight = 1,
        values = {},
    },
    method = "weighted_lesk",
    policy = "top",
    thresholds = thresholds,
})
assert(not mismatched_artifacts, "inventory A plus weights B must be rejected")
local missing_file_pins = pcall(Adapter.create, {
    inventory_path = inventory_path,
    weights_path = weights_path,
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
})
assert(not missing_file_pins, "native file loader must require both artifact pins")
local missing_inventory_pin = pcall(Adapter.create, {
    inventory_path = inventory_path,
    weights_path = weights_path,
    weights_sha256 = Dispatch.sha256_file(weights_path),
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
})
assert(not missing_inventory_pin, "native file loader must require inventory SHA-256")
local wrong_file_pin = pcall(Adapter.create, {
    inventory_path = inventory_path,
    weights_path = weights_path,
    inventory_sha256 = string.rep("0", 64),
    weights_sha256 = Dispatch.sha256_file(weights_path),
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
})
assert(not wrong_file_pin, "native file loader must reject a tampered inventory")
local mismatched_generation = pcall(Adapter.create, {
    inventory = loaded_inventory,
    weights = {
        schema = Dispatch.SCHEMA_WEIGHTS,
        inventory_id = "synthetic-inventory-v2",
        weights_id = "synthetic-weights-v2",
        normalizer_sha256 = runtime_normalizer,
        generation_source_sha256 = "different-generation",
        document_count = 1,
        fallback_weight = 1,
        values = {},
    },
    method = "weighted_lesk",
    policy = "top",
    thresholds = thresholds,
})
assert(not mismatched_generation, "inventory and weights must share generation identity")
local mismatched = pcall(Dispatch.load_weights, weights_path, {
    schema = Dispatch.SCHEMA_WEIGHTS,
    inventory_id = "synthetic-inventory-v2",
    normalizer_sha256 = string.rep("0", 64),
    generation_source_sha256 = "synthetic-lexical-source",
})
assert(not mismatched, "old-normalizer weights must be rejected before scoring")
assert(type(loaded_weights.get) == "function", "weights get installed")
local bad_identity = pcall(Dispatch.load_inventory, inventory_path, {
    schema = Dispatch.SCHEMA_INVENTORY,
    inventory_id = "some-other-inventory",
})
assert(not bad_identity, "mismatched inventory identity fails closed")

-- The same new-lemma case reaches both the batch pipeline and native page
-- adapter, with identical emitted glosses and fallback/fit/overflow behavior.
local loaded_scorers = Dispatch.scorers(loaded_inventory, loaded_weights)
local native = Adapter.create({
    inventory = loaded_inventory,
    weights = loaded_weights,
    method = "weighted_lesk",
    policy = "confidence",
    thresholds = thresholds,
    max_scores_per_page = 12,
    fit_oracle = function(row, text)
        if row.candidate_id == "fit-reject" then return false end
        return true
    end,
})
-- Explicit aliases resolve to the declared canonical entry only. A separate
-- headword with the same surface must not contribute senses.
local aliased = {
    aliases = { children = "child", mice = "mouse", zephyrs = "zephyr" },
    entries = {
        child = { key = "child", senses = {
            { id = "child-sense", gloss = "young person", signature = { "young" } },
        } },
        zephyr = { key = "zephyr", senses = {
            { id = "zephyr-sense", gloss = "gentle breeze", signature = { "gentle" } },
        } },
        mouse = { key = "mouse", senses = {
            { id = "mouse-sense", gloss = "small rodent", signature = { "small" } },
        } },
        children = { key = "children", senses = {
            { id = "children-other", gloss = "other headword", signature = { "other" } },
        } },
    },
}
local alias_entry, alias_canonical = Dispatch.lookup_entry(aliased, "children", "children")
assert(alias_entry and alias_entry.senses[1].id == "child-sense", "explicit alias resolves canonical entry")
assert(alias_canonical == "child", "alias canonical recorded")
assert(aliased.entries.children.senses[1].id == "children-other", "original headword untouched")
local unaliased = Dispatch.lookup_entry(aliased, "children", "children", false)
assert(unaliased.senses[1].id == "child-sense", "alias is used for lookup")
local plural, plural_canonical = Dispatch.lookup_entry(aliased, "zephyrs", "zephyrs")
assert(plural and plural.senses[1].id == "zephyr-sense",
    "surface and lemma aliases resolve when they name the alias")
assert(plural_canonical == "zephyr", "plural alias canonical recorded")
assert(aliased.entries.zephyr.senses[1].id == "zephyr-sense", "canonical headword senses intact")
local shared_cases = {
    case({ candidate_id = "clear", baseline_ordinal = 1, cap_eligible = true }),
    case({
        candidate_id = "fit-reject", baseline_ordinal = 2, cap_eligible = true,
        sentence = "A zephyr carries a gentle breeze",
        target_byte = assert(("A zephyr carries a gentle breeze"):find("zephyr", 1, true)),
    }),
    case({
        candidate_id = "alias", lemma = "children", surface = "children",
        sentence = "The children are young", target_byte = 5,
        baseline_ordinal = 3, cap_eligible = true,
        baseline_gloss = "default child",
        fit_result = { ["young person"] = true },
    }),
    case({
        candidate_id = "plural-alias", lemma = "zephyrs", surface = "Zephyrs",
        sentence = "Zephyrs are gentle", target_byte = 1,
        baseline_ordinal = 4, cap_eligible = true,
        baseline_gloss = "default zephyr",
        fit_result = { ["a gentle breeze"] = true },
    }),
    case({ candidate_id = "overflow", baseline_ordinal = 13, cap_eligible = false }),
}
local scope = { document = "synthetic-book", page = 1, layout = "test-layout" }
local no_oracle = Adapter.create({
    inventory = loaded_inventory,
    weights = loaded_weights,
    method = "weighted_lesk",
    policy = "top",
    thresholds = thresholds,
    max_scores_per_page = 12,
})
local no_oracle_rows = no_oracle:score_page({ shared_cases[1] }, scope, {})
assert(no_oracle_rows[1].status == "unfit" and no_oracle_rows[1].fallback_reason == "fit",
    "native replacement without renderer oracle fails closed")
assert(no_oracle_rows[1].fit_reason == "fit",
    "native missing oracle reason is explicit")
assert(no_oracle_rows[1].emitted_gloss == "default zephyr", "native missing oracle keeps baseline")

for _, policy in ipairs({ "default", "confidence", "top" }) do
    local batch_rows = {}
    for _, occurrence in ipairs(shared_cases) do
        batch_rows[#batch_rows + 1] = Dispatch.run_case({
            data = loaded_inventory,
            scorers = loaded_scorers,
            method = "weighted_lesk",
            policy = policy,
            thresholds = thresholds,
            limits = { max_scores_per_page = 12 },
            config = {},
            fit_basis = "explicit",
            fit_result = function(text)
                return occurrence.candidate_id ~= "fit-reject"
            end,
        }, occurrence)
    end
    local native_rows = native:score_page(shared_cases, scope, { policy = policy })
    assert(#native_rows == #batch_rows, "native/batch row counts")
    for index = 1, #batch_rows do
        local expected, actual = batch_rows[index], native_rows[index]
        assert(actual.candidate_id == expected.candidate_id, "native/batch occurrence identity")
        assert(actual.emitted_gloss == expected.emitted_gloss,
            ("native/batch emitted gloss differs for %s/%s"):format(policy, actual.candidate_id))
        assert(actual.baseline_ordinal == expected.baseline_ordinal, "native/batch ordinal")
        local actual_reason = actual.fallback_reason or ""
        local expected_reason = expected.fallback_reason or ""
        assert(actual_reason == expected_reason,
            ("native/batch fallback differs for %s/%s: %s vs %s")
                :format(policy, actual.candidate_id, tostring(actual_reason),
                    tostring(expected_reason)))
        assert(actual.painted == true, "baseline painted occurrence retained")
        assert(actual.sense_id == expected.sense_id, "native/batch sense_id")
    end
    assert(Dispatch.same_painted_ids(batch_rows, native_rows), "native/batch painted IDs agree")
    local by_id = {}
    for _, row in ipairs(native_rows) do by_id[row.candidate_id] = row end
    if policy == "default" then
        assert(by_id.clear.emitted_gloss == "default zephyr", "default keeps new-lemma baseline")
        assert(by_id.clear.fallback_reason == "baseline", "default policy reason")
        assert(by_id["fit-reject"].fallback_reason == "baseline", "default does not score fit")
    else
        assert(by_id.clear.emitted_gloss == "a gentle breeze", "new lemma reached both paths")
        assert(by_id["fit-reject"].fallback_reason == "fit", "fit fallback agrees")
        assert(by_id["fit-reject"].fit_fallback == true, "fit fallback marked")
    end
    assert(by_id.overflow.fallback_reason == "overflow", "overflow fallback agrees")
    assert(by_id.overflow.candidate_lemma == nil, "overflow artifact has no candidate_lemma")
    assert(by_id.alias.candidate_lemma == "child", "alias artifact records canonical child")
    assert(by_id["plural-alias"].candidate_lemma == "zephyr", "plural alias artifact records canonical zephyr")
    if policy ~= "default" then
        assert(by_id.alias.sense_id == "child-sense", "alias resolves only canonical senses")
        assert(by_id["plural-alias"].sense_id == "zephyr-breeze",
            "plural alias resolves canonical senses")
    end
end

-- Per-occurrence context radius must be honored identically by batch and
-- native: a cue two tokens away is outside window=1.
local narrow_data = {
    inventory_id = "synthetic-inventory-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
    entries = { windowlemma = { key = "windowlemma", senses = {
        { id = "window-near", gloss = "near gloss", signature = { "needle" } },
        { id = "window-far", gloss = "far gloss", signature = { "distant" } },
    } } },
}
local narrow_weights = {
    schema = Dispatch.SCHEMA_WEIGHTS,
    inventory_id = "synthetic-inventory-v2",
    weights_id = "synthetic-weights-v2",
    normalizer_sha256 = runtime_normalizer,
    generation_source_sha256 = "synthetic-lexical-source",
    document_count = 1,
    fallback_weight = 1,
    values = { needle = 1, distant = 1 },
}
function narrow_weights.get(term) return narrow_weights.values[term] or 1 end
local narrow_scorers = Dispatch.scorers(narrow_data, narrow_weights)
local narrow = case({
    candidate_id = "narrow", lemma = "windowlemma", surface = "windowlemma",
    sentence = "windowlemma needle filler distant", target_byte = 1,
    baseline_gloss = "default window", window_tokens = 1,
    fit_result = { ["near gloss"] = true },
})
local narrow_batch = Dispatch.run_case({
    data = narrow_data, scorers = narrow_scorers, method = "weighted_lesk",
    policy = "confidence", thresholds = thresholds,
    limits = { max_scores_per_page = 12 },
    config = { window_tokens = 10, max_bytes = 512 },
    fit_basis = "synthetic_oracle",
}, narrow)
local narrow_adapter = Adapter.create({
    inventory = narrow_data, weights = narrow_weights,
    method = "weighted_lesk", policy = "confidence", thresholds = thresholds,
    window_tokens = 10, max_scores_per_page = 12,
    fit_oracle = function(row, text) return true end,
})
local narrow_native = narrow_adapter:score_page({ narrow }, scope, { window_tokens = 10 })
assert(narrow_batch.sense_id == narrow_native[1].sense_id, "per-row window applies in both runners")
assert(narrow_batch.sense_id == "window-near", "far cue excluded by per-row window")
assert(narrow_native[1].sense_id == "window-near", "native honors per-row window")

-- Cache identity is page scope + exact occurrence; ordinals > 12 do no work.
local page_rows = {}
for ordinal = 1, 16 do
    page_rows[#page_rows + 1] = case({
        candidate_id = "page-" .. ordinal,
        baseline_ordinal = ordinal,
        cap_eligible = ordinal <= 12,
        sentence = "A zephyr carries a gentle breeze number " .. ordinal,
        target_byte = assert(("A zephyr carries a gentle breeze number " .. ordinal):find("zephyr", 1, true)),
    })
end
local page_adapter = native_adapter("top")
local stats_before = page_adapter.stats_for()
local first, first_stats = page_adapter:score_page(page_rows, scope, {})
local stats_after = page_adapter.stats_for()
assert(first_stats.overflow == 4, "four rows over the cap")
assert(stats_after.score_calls - stats_before.score_calls == 12, "only cap-eligible rows are scored")
assert(stats_after.lookups - stats_before.lookups == 12, "overflow does not reach lookup")
assert(stats_after.prepared_contexts - stats_before.prepared_contexts == 12,
    "overflow does not reach context preparation")
assert(stats_after.token_extractions - stats_before.token_extractions == 12,
    "overflow does not reach token extraction")
for index = 13, 16 do
    assert(first[index].fallback_reason == "overflow", "page overflow row")
    assert(first[index].emitted_gloss == "default zephyr", "page overflow baseline")
    assert(first[index].candidate_lemma == nil, "page overflow has no candidate_lemma")
end
local second = page_adapter:score_page(page_rows, scope, {})
assert(second[1].cached and second[12].cached, "same page cache hit")
assert(second[13].cached, "overflow fallback is replayed without lookup/scoring")
local changed = page_adapter:score_page(page_rows, { document = "synthetic-book", page = 2, layout = "test-layout" }, {})
assert(not changed[1].cached, "page change invalidates the result cache")

-- Cache identity includes fit evidence. A different renderer verdict for the
-- same occurrence must never replay the previously selected replacement.
local fit_cache_adapter = native_adapter("top")
local fit_case = case({
    candidate_id = "fit-cache",
    baseline_ordinal = 1,
    cap_eligible = true,
    fit_result = { ["a gentle breeze"] = true },
})
local fit_accepted = fit_cache_adapter:score_page({ fit_case }, scope, {})
assert(fit_accepted[1].status == "selected", "first fit evidence accepted")
fit_case.fit_result = { ["a gentle breeze"] = false }
local fit_rejected, fit_cache_stats = fit_cache_adapter:score_page({ fit_case }, scope, {})
assert(fit_rejected[1].cached ~= true, "changed fit evidence must miss the result cache")
assert(fit_rejected[1].status == "unfit" and fit_rejected[1].emitted_gloss == "default zephyr",
    "changed fit evidence uses the new verdict")
assert(fit_cache_stats.cache_hits == 0, "fit-evidence change cannot hit the cache")

for _, path in ipairs(temporary) do os.remove(path) end
print("WSD dispatch v2 tests passed")