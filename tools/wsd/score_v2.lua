-- Development-only v2 batch runner.
--
-- argv: root, output, inventory path, weights path
-- stdin: {
--   cases = [{ candidate_id, page, baseline_ordinal, cap_eligible, surface,
--               lemma, sentence, target_byte, baseline_gloss, locator }],
--   config = {
--     methods = [name], policies = ["default"|"confidence"|"top"],
--     thresholds = {min_score, min_margin}, limits = {...},
--     inventory_id, weights_id, signature_weights_id, phrases_id,
--     window_tokens, max_bytes, fit_basis
--   }
-- }
-- output: { [method] = { [policy] = [row, ...] } }
--
-- The runner always loads caller-named v2 artifacts; it never falls back to the
-- historical fixed 32-lemma inventory or IDF modules.
local root = assert(arg[1], "pass repository path")
local output = assert(arg[2], "pass output path")
local inventory_path = assert(arg[3], "pass v2 inventory path")
local weights_path = assert(arg[4], "pass v2 weights path")
-- The runtime cwd is KOReader, so both the plugin tree and the repository
-- tools tree must be resolved from the explicit root, never from cwd.
package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path

local json = require("json")
local Dispatch = require("tools/wsd/dispatch_v2")
local input = assert(json.decode(io.read("*a")))
assert(type(input) == "table" and type(input.cases) == "table", "input cases must be a table")
local config = input.config or {}
local inventory_id = config.inventory_id
local weights_id = config.weights_id
assert(type(inventory_id) == "string" and inventory_id ~= "", "config.inventory_id is required")
assert(type(weights_id) == "string" and weights_id ~= "", "config.weights_id is required")

assert(type(config.inventory_sha256) == "string" and config.inventory_sha256 ~= "",
    "config.inventory_sha256 pin is required")
assert(type(config.weights_sha256) == "string" and config.weights_sha256 ~= "",
    "config.weights_sha256 pin is required")
local data = Dispatch.load_inventory(inventory_path, {
    schema = Dispatch.SCHEMA_INVENTORY,
    inventory_id = inventory_id,
    sha256 = config.inventory_sha256,
    normalizer_sha256 = config.normalizer_sha256,
    generation_source_sha256 = config.generation_source_sha256,
    runtime_stopwords = true,
})
local weights = Dispatch.load_weights(weights_path, {
    schema = Dispatch.SCHEMA_WEIGHTS,
    inventory_id = inventory_id,
    weights_id = weights_id,
    sha256 = config.weights_sha256,
    normalizer_sha256 = config.normalizer_sha256,
    generation_source_sha256 = config.generation_source_sha256,
})
Dispatch.bind_artifacts(data, weights)
local signature_weights
if config.signature_weights_path then
    assert(type(config.signature_weights_sha256) == "string", "signature weights SHA-256 pin is required")
    signature_weights = Dispatch.load_weights(config.signature_weights_path, {
        schema = Dispatch.SCHEMA_WEIGHTS,
        inventory_id = inventory_id,
        weights_id = config.signature_weights_id,
        sha256 = config.signature_weights_sha256,
        normalizer_sha256 = config.normalizer_sha256,
        generation_source_sha256 = config.generation_source_sha256,
    })
end
local phrases
if config.phrases_path then
    assert(type(config.phrases_sha256) == "string", "phrases SHA-256 pin is required")
    Dispatch.verify_artifact(config.phrases_path, config.phrases_sha256, "phrases")
    local chunk = assert(loadfile(config.phrases_path), "cannot load phrases: " .. config.phrases_path)
    phrases = chunk()
    assert(type(phrases) == "table" and type(phrases.entries) == "table", "invalid phrases artifact")
end

local methods = config.methods or { "simplified_lesk", "weighted_lesk" }
local policies = config.policies or { "default", "confidence", "top" }
assert(type(methods) == "table" and #methods > 0, "at least one scoring method is required")
assert(type(policies) == "table" and #policies > 0, "at least one policy is required")
local scorers = Dispatch.scorers(data, weights, {
    signature_weights = signature_weights,
    phrases = phrases,
    bm25 = config.bm25,
    pos = config.pos,
})

local limits = {
    max_scores_per_page = config.max_scores_per_page,
    max_hint_bytes = config.max_hint_bytes,
    max_width = config.max_width,
}
local case_config = {
    window_tokens = config.window_tokens or Dispatch.WINDOW_TOKENS,
    max_bytes = config.max_bytes or Dispatch.MAX_BYTES,
}
for key, value in pairs(config.scorer_config or {}) do case_config[key] = value end

local cases, seen_cases = {}, {}
for index, case in ipairs(input.cases) do
    assert(type(case) == "table", "case " .. index .. " must be a table")
    assert(type(case.candidate_id) == "string" and case.candidate_id ~= "", "case candidate_id is required")
    assert(not seen_cases[case.candidate_id], "duplicate candidate_id: " .. case.candidate_id)
    seen_cases[case.candidate_id] = true
    assert(type(case.baseline_ordinal) == "number", "case baseline_ordinal is required")
    cases[#cases + 1] = case
end
-- Preserve the caller's manifest order: the driver and evaluator bind every
-- arm to that order. Ordinals still govern admission per occurrence.
local result = {}
for _, method in ipairs(methods) do
    assert(type(scorers[method]) == "function", "unsupported v2 scoring method: " .. tostring(method))
    result[method] = {}
    for _, policy in ipairs(policies) do
        local rows = {}
        for _, case in ipairs(cases) do
            local ctx = {
                data = data,
                scorers = scorers,
                method = method,
                policy = policy,
                thresholds = config.thresholds,
                limits = limits,
                config = case_config,
                fit_basis = config.fit_basis or "bytes",
                -- Per-case renderer evidence lives on the case.
                fit_result = nil,
            }
            rows[#rows + 1] = Dispatch.run_case(ctx, case)
        end
        result[method][policy] = rows
    end
end

local null = json.util and json.util.null and json.util.null() or nil
if null ~= nil then
    for _, method_rows in pairs(result) do
        for _, policy_rows in pairs(method_rows) do
            for _, row in ipairs(policy_rows) do
                if row.candidate_lemma == nil then row.candidate_lemma = null end
            end
        end
    end
end

local file = assert(io.open(output, "wb"))
file:write(json.encode(result), "\n")
file:close()