-- Shared, pure v2 WSD dispatch. Batch and native paths both call this module so
-- the selected sense, fallback reason and exact emitted gloss cannot diverge.
--
-- Ranking is raw evidence only. Policy selection happens exactly once here.
-- The page cap uses the captured full-page baseline ordinal, never the index
-- of a sampled case. A replacement that cannot be painted keeps the baseline.
local Words = require("lexiread/words")
local Lesk = require("lexiread/lesk")
local Tokens = require("lexiread/wsd/tokens")
local Policy = require("lexiread/wsd/policy")
local Scoring = require("lexiread/wsd/scoring")
local Weighted = require("lexiread/wsd/weighted")
local BM25 = require("lexiread/wsd/bm25")
local Cosine = require("lexiread/wsd/cosine")
local Collocation = require("lexiread/wsd/collocation")
local Pos = require("lexiread/wsd/pos")

-- The runtime may start with cwd=KOReader. Callers that load this file by
-- absolute path get both the plugin tree and the repository tools tree added
-- explicitly; callers that already configured package.path are unaffected.
do
    local source = debug.getinfo(1, "S").source
    local root = source and source:sub(1, 1) == "@"
        and source:sub(2):match("^(.*)[/\\]tools[/\\]wsd[/\\]dispatch_v2%.lua$")
    if root then
        package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path
    end
end

local Dispatch = {}

Dispatch.MAX_SCORES_PER_PAGE = 12
Dispatch.MAX_HINT_BYTES = 160
Dispatch.WINDOW_TOKENS = 10
Dispatch.MAX_BYTES = 512
Dispatch.SCHEMA_INVENTORY = "lexiread-lesk-runtime-v2"
Dispatch.SCHEMA_WEIGHTS = "lexiread-wsd-weights-v2"

-- Small self-contained SHA-256 so artifact bytes can be pinned in Lua as well
-- as in Python. No KOReader/network dependency.
local BYTE, CHAR, FLOOR = string.byte, string.char, math.floor

local function band(a, b)
    a = a % 4294967296
    b = b % 4294967296
    local result, bit_value = 0, 1
    for _ = 1, 32 do
        local abit, bbit = a % 2, b % 2
        if abit == 1 and bbit == 1 then result = result + bit_value end
        a = (a - abit) / 2
        b = (b - bbit) / 2
        bit_value = bit_value * 2
    end
    return result
end

local function bxor(a, b, c, d)
    a = a % 4294967296
    b = b % 4294967296
    if c ~= nil then c = c % 4294967296 end
    if d ~= nil then d = d % 4294967296 end
    local result, bit_value = 0, 1
    for _ = 1, 32 do
        local abit, bbit = a % 2, b % 2
        local value = (abit + bbit) % 2
        if c ~= nil then
            local cbit = c % 2
            value = (value + cbit) % 2
            c = (c - cbit) / 2
        end
        if d ~= nil then
            local dbit = d % 2
            value = (value + dbit) % 2
            d = (d - dbit) / 2
        end
        if value == 1 then result = result + bit_value end
        a = (a - abit) / 2
        b = (b - bbit) / 2
        bit_value = bit_value * 2
    end
    return result
end

local function bnot(a)
    return 0xffffffff - band(a, 0xffffffff)
end

local function bor(a, b, c, d)
    local result, bit_value = 0, 1
    a, b = a % 4294967296, b % 4294967296
    if c ~= nil then c = c % 4294967296 end
    if d ~= nil then d = d % 4294967296 end
    for _ = 1, 32 do
        local bit = (a % 2) + (b % 2)
        if c ~= nil then bit = bit + (c % 2) end
        if d ~= nil then bit = bit + (d % 2) end
        if bit > 0 then result = result + bit_value end
        a = (a - a % 2) / 2
        b = (b - b % 2) / 2
        if c ~= nil then c = (c - c % 2) / 2 end
        if d ~= nil then d = (d - d % 2) / 2 end
        bit_value = bit_value * 2
    end
    return result
end

local function rshift(value, count)
    return FLOOR(band(value, 0xffffffff) / 2 ^ count)
end

local function lshift(value, count)
    return band(value * 2 ^ count, 0xffffffff)
end

local function rrotate(value, count)
    value = band(value, 0xffffffff)
    return bor(rshift(value, count), lshift(value, 32 - count))
end

local K = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
}
local function sha256_bytes(message)
    local length = #message
    local bit_length = length * 8
    message = message .. "\128" .. string.rep("\0", (55 - length) % 64)
    message = message .. CHAR(FLOOR(bit_length / 2 ^ 56) % 256, FLOOR(bit_length / 2 ^ 48) % 256,
        FLOOR(bit_length / 2 ^ 40) % 256, FLOOR(bit_length / 2 ^ 32) % 256,
        FLOOR(bit_length / 2 ^ 24) % 256, FLOOR(bit_length / 2 ^ 16) % 256,
        FLOOR(bit_length / 2 ^ 8) % 256, bit_length % 256)
    local h0, h1, h2, h3 = 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a
    local h4, h5, h6, h7 = 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    for chunk = 1, #message, 64 do
        local w = {}
        for index = 0, 15 do
            local offset = chunk + index * 4
            local a, b, c, d = BYTE(message, offset, offset + 3)
            w[index] = bor(lshift(a, 24), lshift(b, 16), lshift(c, 8), d)
        end
        for index = 16, 63 do
            local x, y = w[index - 15], w[index - 2]
            local s0 = bxor(rrotate(x, 7), rrotate(x, 18), rshift(x, 3))
            local s1 = bxor(rrotate(y, 17), rrotate(y, 19), rshift(y, 10))
            w[index] = band(w[index - 16] + s0 + w[index - 7] + s1, 0xffffffff)
        end
        local a, b, c, d, e, f, g, h = h0, h1, h2, h3, h4, h5, h6, h7
        for index = 0, 63 do
            local s1 = bxor(rrotate(e, 6), rrotate(e, 11), rrotate(e, 25))
            local choice = bxor(band(e, f), band(bnot(e), g))
            local temp1 = band(h + s1 + choice + K[index + 1] + w[index], 0xffffffff)
            local s0 = bxor(rrotate(a, 2), rrotate(a, 13), rrotate(a, 22))
            local majority = bxor(band(a, b), band(a, c), band(b, c))
            local temp2 = band(s0 + majority, 0xffffffff)
            h, g, f, e, d, c, b, a = g, f, e, band(d + temp1, 0xffffffff), c, b, a,
                band(temp1 + temp2, 0xffffffff)
        end
        h0 = band(h0 + a, 0xffffffff); h1 = band(h1 + b, 0xffffffff)
        h2 = band(h2 + c, 0xffffffff); h3 = band(h3 + d, 0xffffffff)
        h4 = band(h4 + e, 0xffffffff); h5 = band(h5 + f, 0xffffffff)
        h6 = band(h6 + g, 0xffffffff); h7 = band(h7 + h, 0xffffffff)
    end
    local function hex(value)
        value = band(value, 0xffffffff)
        return string.format("%04x%04x", FLOOR(value / 65536) % 65536, value % 65536)
    end
    return hex(h0) .. hex(h1) .. hex(h2) .. hex(h3)
        .. hex(h4) .. hex(h5) .. hex(h6) .. hex(h7)
end

function Dispatch.sha256_file(path)
    local file = assert(io.open(path, "rb"), "cannot open artifact: " .. tostring(path))
    local bytes = file:read("*a")
    file:close()
    return sha256_bytes(bytes)
end

function Dispatch.verify_artifact(path, expected_sha256, label)
    if expected_sha256 == nil then return true end
    assert(type(expected_sha256) == "string" and expected_sha256 ~= "",
        (label or "artifact") .. " SHA-256 pin is required")
    local actual = Dispatch.sha256_file(path)
    if actual ~= expected_sha256:lower() then
        error(("%s SHA-256 mismatch for %s: expected %s, got %s")
            :format(label or "artifact", tostring(path), tostring(expected_sha256), actual))
    end
    return true
end

Dispatch.NORMALIZER_SOURCES = {
    "lexiread.koplugin/lexiread/wsd/tokens.lua",
    "lexiread.koplugin/lexiread/lesk.lua",
    "lexiread.koplugin/lexiread/words.lua",
}

function Dispatch.repository_root()
    local source = debug.getinfo(1, "S").source
    if source and source:sub(1, 1) == "@" then
        local path = source:sub(2)
        local suffix = "/tools/wsd/dispatch_v2.lua"
        if path:sub(-#suffix) == suffix then
            return path:sub(1, #path - #suffix)
        end
    end
end

local function runtime_file_sha(relative)
    local root = Dispatch.repository_root()
    assert(root, "cannot locate repository root for runtime binding")
    local file = assert(io.open(root .. "/" .. relative, "rb"))
    local bytes = file:read("*a")
    file:close()
    -- Canonical source identity: CRLF -> LF only. No other bytes change.
    bytes = bytes:gsub("\r\n", "\n")
    return sha256_bytes(bytes)
end

function Dispatch.runtime_normalizer_sha256()
    local parts = {}
    for _, relative in ipairs(Dispatch.NORMALIZER_SOURCES) do
        parts[#parts + 1] = relative .. "\0" .. runtime_file_sha(relative)
    end
    return sha256_bytes(table.concat(parts, "\n"))
end

local function first_field(data, names)
    for _, name in ipairs(names) do
        if data[name] ~= nil then return data[name] end
    end
end

-- Reject a normalizer/generation mismatch before scoring. An inventory or
-- weight artifact must carry the same runtime normalizer hash and the same
-- lexical generation source hash as the caller's pinned expectation.
function Dispatch.verify_generation_binding(data, expected, label)
    expected = expected or {}
    label = label or "artifact"
    local required = expected.require_generation_binding ~= false
    local normalizer = first_field(data, {
        "normalizer_sha256", "normalization_sha256", "tokenizer_sha256",
    })
    local generation = first_field(data, {
        "generation_source_sha256", "lexical_source_sha256", "source_sha256",
    })
    if required and (type(normalizer) ~= "string" or normalizer == "") then
        error(label .. " is missing normalizer_sha256")
    end
    if required and (type(generation) ~= "string" or generation == "") then
        error(label .. " is missing generation_source_sha256")
    end
    if expected.normalizer_sha256 and normalizer ~= expected.normalizer_sha256 then
        error(("%s normalizer mismatch: expected %s, got %s")
            :format(label, tostring(expected.normalizer_sha256), tostring(normalizer)))
    end
    if expected.generation_source_sha256 and generation ~= expected.generation_source_sha256 then
        error(("%s generation source mismatch: expected %s, got %s")
            :format(label, tostring(expected.generation_source_sha256), tostring(generation)))
    end
    if normalizer and expected.runtime_normalizer ~= false then
        local actual = Dispatch.runtime_normalizer_sha256()
        if normalizer ~= actual then
            error(("%s normalizer does not match runtime tokenizer: expected %s, got %s")
                :format(label, actual, tostring(normalizer)))
        end
    end
    return true
end

local POLICIES = {
    default = "default",
    baseline = "default",
    confidence = "confidence",
    top = "top",
    top_score = "top",
    ["top-score"] = "top",
}

local function finite(value)
    return type(value) == "number" and value == value and value ~= math.huge and value ~= -math.huge
end

local function normalized_policy(policy)
    local normalized = POLICIES[policy or "confidence"]
    if not normalized then error("Unknown v2 policy: " .. tostring(policy)) end
    return normalized
end

local function clean(text)
    return Words.clean(text)
end

local function copy_into(target, extra)
    if extra then
        for key, value in pairs(extra) do target[key] = value end
    end
    return target
end

-- A fallback always keeps the exact baseline display gloss. Callers may add
-- diagnostic fields but may never substitute a candidate gloss here.
function Dispatch.fallback(case, status, reason, extra)
    local baseline = clean(case.baseline_gloss)
    local row = {
        candidate_id = case.candidate_id,
        case_id = case.candidate_id,
        page = case.page,
        baseline_ordinal = case.baseline_ordinal,
        cap_eligible = case.cap_eligible,
        lemma = case.lemma,
        candidate_lemma = case.candidate_lemma,
        context_id = case.locator,
        locator = case.locator,
        status = status,
        fallback_reason = reason,
        gloss = baseline,
        emitted_gloss = baseline,
        baseline_gloss = baseline,
        changed = false,
        painted = true,
        unsupported_tokens = case.unsupported_tokens or 0,
    }
    return copy_into(row, extra)
end

local function set_difference(left, right)
    for key in pairs(left) do
        if not right[key] then return key end
    end
end

local function stopword_set(list)
    assert(type(list) == "table", "stopwords must be a table")
    local result = {}
    for _, word in ipairs(list) do
        assert(type(word) == "string", "stopwords must contain strings")
        result[word] = true
    end
    return result
end

local function check_stopwords(actual, expected, label)
    local a, b = stopword_set(actual), stopword_set(expected)
    local missing, extra = set_difference(b, a), set_difference(a, b)
    if missing or extra then
        error(("%s stopwords differ from the runtime tokenizer (missing=%s extra=%s)")
            :format(label, tostring(missing), tostring(extra)))
    end
end

-- Load the explicitly supplied v2 inventory. File-byte hashing lives in the
-- Python driver; this identity check prevents loading a different artifact
-- from the one the caller named.
function Dispatch.load_inventory(path, expected)
    assert(type(path) == "string" and path ~= "", "inventory path is required")
    if type(expected) == "string" then expected = { inventory_id = expected } end
    expected = expected or {}
    Dispatch.verify_artifact(path, expected.sha256 or expected.file_sha256, "inventory")
    local chunk = assert(loadfile(path), "cannot load inventory: " .. path)
    local data = chunk()
    assert(type(data) == "table", "inventory must return a table: " .. path)
    if expected.schema and data.schema ~= expected.schema then
        error(("inventory schema mismatch: expected %s, got %s")
            :format(tostring(expected.schema), tostring(data.schema)))
    end
    if expected.inventory_id and data.inventory_id ~= expected.inventory_id then
        error(("inventory_id mismatch: expected %s, got %s")
            :format(tostring(expected.inventory_id), tostring(data.inventory_id)))
    end
    assert(type(data.entries) == "table", "inventory entries must be a table")
    assert(next(data.entries) ~= nil, "inventory has no entries")
    assert(type(data.stopwords) == "table", "inventory stopwords must be a table")
    Dispatch.verify_generation_binding(data, expected, "inventory")
    if expected.stopwords then
        check_stopwords(data.stopwords, expected.stopwords, "inventory")
    end
    if expected.runtime_stopwords then
        local runtime = require("lexiread/lesk_data")
        check_stopwords(data.stopwords, runtime.stopwords, "inventory")
    end
    return data
end

-- Bind the exact inventory and weights artifacts to each other. Callers may
-- omit their own identity options only when these fields agree.
function Dispatch.bind_artifacts(inventory, weights)
    assert(type(inventory) == "table", "inventory must be a table")
    assert(type(weights) == "table", "weights must be a table")
    local inventory_id = inventory.inventory_id
    local weights_inventory = weights.inventory_id
    if type(inventory_id) ~= "string" or inventory_id == "" then
        error("inventory is missing inventory_id")
    end
    if type(weights_inventory) ~= "string" or weights_inventory == "" then
        error("weights are missing inventory_id")
    end
    if inventory_id ~= weights_inventory then
        error(("inventory/weights inventory_id mismatch: %s vs %s")
            :format(tostring(inventory_id), tostring(weights_inventory)))
    end
    local generation = inventory.generation_source_sha256
    local weights_generation = weights.generation_source_sha256
    if type(generation) ~= "string" or generation == "" then
        error("inventory is missing generation_source_sha256")
    end
    if type(weights_generation) ~= "string" or weights_generation == "" then
        error("weights are missing generation_source_sha256")
    end
    if generation ~= weights_generation then
        error(("inventory/weights generation_source_sha256 mismatch: %s vs %s")
            :format(tostring(generation), tostring(weights_generation)))
    end
    local normalizer = inventory.normalizer_sha256
    local weights_normalizer = weights.normalizer_sha256
    if type(normalizer) ~= "string" or normalizer == "" then
        error("inventory is missing normalizer_sha256")
    end
    if type(weights_normalizer) ~= "string" or weights_normalizer == "" then
        error("weights are missing normalizer_sha256")
    end
    if normalizer ~= weights_normalizer then
        error("inventory/weights normalizer_sha256 mismatch")
    end
    local runtime = Dispatch.runtime_normalizer_sha256()
    if normalizer ~= runtime then
        error(("artifacts were built for normalizer %s, runtime is %s")
            :format(tostring(normalizer), runtime))
    end
    return true
end

local function install_weight_getter(data)
    if type(data.get) == "function" then return data end
    assert(type(data.values) == "table", "weights need get or a values table")
    local values = data.values
    local fallback = data.fallback_weight
    assert(type(fallback) == "number", "weights fallback_weight must be a number")
    data.get = function(term)
        local value = values[term]
        if value == nil then return fallback end
        return value
    end
    return data
end

function Dispatch.load_weights(path, expected)
    assert(type(path) == "string" and path ~= "", "weights path is required")
    if type(expected) == "string" then expected = { inventory_id = expected } end
    expected = expected or {}
    Dispatch.verify_artifact(path, expected.sha256 or expected.file_sha256, "weights")
    local chunk = assert(loadfile(path), "cannot load weights: " .. path)
    local data = chunk()
    assert(type(data) == "table", "weights must return a table: " .. path)
    if expected.schema and data.schema ~= expected.schema then
        error(("weights schema mismatch: expected %s, got %s")
            :format(tostring(expected.schema), tostring(data.schema)))
    end
    if expected.inventory_id and data.inventory_id ~= expected.inventory_id then
        error(("weights inventory_id mismatch: expected %s, got %s")
            :format(tostring(expected.inventory_id), tostring(data.inventory_id)))
    end
    if expected.weights_id and data.weights_id ~= expected.weights_id then
        error(("weights_id mismatch: expected %s, got %s")
            :format(tostring(expected.weights_id), tostring(data.weights_id)))
    end
    assert(type(data.document_count) == "number" and data.document_count > 0,
        "weights document_count must be positive")
    Dispatch.verify_generation_binding(data, expected, "weights")
    return install_weight_getter(data)
end

function Dispatch.prepare_weights(data, expected)
    assert(type(data) == "table", "weights must be a table")
    expected = expected or {}
    if expected.inventory_id and data.inventory_id ~= expected.inventory_id then
        error("weights inventory_id mismatch")
    end
    if expected.weights_id and data.weights_id ~= expected.weights_id then
        error("weights_id mismatch")
    end
    assert(type(data.document_count) == "number" and data.document_count > 0,
        "weights document_count must be positive")
    Dispatch.verify_generation_binding(data, expected, "weights")
    return install_weight_getter(data)
end

-- Raw ranking construction mirrors tools/wsd/score.lua's simple ranking:
-- score descending, then sense_id ascending. No threshold is applied.
function Dispatch.ranking_from_scores(entry, scores)
    local ranking = {}
    if type(entry) ~= "table" or type(entry.senses) ~= "table" or type(scores) ~= "table" then
        return ranking
    end
    for _, sense in ipairs(entry.senses) do
        if scores[sense.id] ~= nil then
            ranking[#ranking + 1] = {
                sense_id = sense.id,
                gloss = sense.gloss,
                score = scores[sense.id],
            }
        end
    end
    table.sort(ranking, function(a, b)
        if a.score == b.score then return a.sense_id < b.sense_id end
        return a.score > b.score
    end)
    return ranking
end

local function simplified_score(content, entry)
    local rejected = Scoring.reject(content, entry)
    if rejected then return rejected end
    local scores = {}
    for _, sense in ipairs(entry.senses) do
        local seen, score = {}, 0
        for _, raw in ipairs(sense.signature or {}) do
            local term = Tokens.normal(raw)
            if not seen[term] and content.unique[term] then
                seen[term] = true
                score = score + 1
            end
        end
        scores[sense.id] = score
    end
    return {
        status = "scored",
        scores = scores,
        ranking = Dispatch.ranking_from_scores(entry, scores),
        context_tokens = content.context_tokens or 0,
    }
end

local function pos_score(content, entry, config)
    local raw = simplified_score(content, entry)
    if raw.status ~= "scored" then return raw end
    local ranking, inferred = Pos.adjust(raw.ranking, content, config)
    local scores = {}
    for _, candidate in ipairs(ranking) do scores[candidate.sense_id] = candidate.score end
    return {
        status = "scored",
        scores = scores,
        ranking = ranking,
        context_tokens = raw.context_tokens,
        pos_inferred = inferred,
    }
end

-- Build the raw scorers once. No scorer in this table applies a policy.
function Dispatch.scorers(data, weights, options)
    options = options or {}
    local signature_weights = options.signature_weights or weights
    local stats = {
        idf = weights,
        average_length = options.average_length or BM25.average_length(data),
    }
    local scorers = {
        simplified_lesk = simplified_score,
        weighted_lesk = function(content, entry)
            return Weighted.score(content, entry, weights)
        end,
        weighted_signature_idf = function(content, entry)
            return Weighted.score(content, entry, signature_weights)
        end,
        bm25 = function(content, entry)
            return BM25.score(content, entry, stats, options.bm25)
        end,
        tfidf_cosine = function(content, entry)
            return Cosine.score(content, entry, weights)
        end,
        pos_filter = function(content, entry)
            return pos_score(content, entry, options.pos)
        end,
    }
    if options.phrases then
        scorers.collocation = function(content, entry)
            return Collocation.score(content, entry, options.phrases)
        end
    end
    return scorers
end

-- Validate a raw ranking. Invalid evidence must never be repaired into a
-- plausible-looking selection.
local function validate_ranking(ranking)
    if type(ranking) ~= "table" then return false end
    local seen, previous = {}, nil
    for _, row in ipairs(ranking) do
        if type(row) ~= "table" or type(row.sense_id) ~= "string" or row.sense_id == ""
            or type(row.gloss) ~= "string" or row.gloss == ""
            or not finite(row.score) then
            return false
        end
        if seen[row.sense_id] then return false end
        if previous ~= nil and row.score > previous then return false end
        seen[row.sense_id] = true
        previous = row.score
    end
    return true
end

-- The only policy decision point. `default` emits the baseline, `confidence`
-- uses the frozen Policy thresholds, and `top` always takes a deterministic
-- top row, including a zero score or an exact tie.
function Dispatch.select(policy, ranking, config)
    policy = normalized_policy(policy)
    if not validate_ranking(ranking) then
        return {
            status = "invalid_scores",
            fallback_reason = "invalid_scores",
            diagnostic = "nonfinite_or_invalid_ranking",
        }
    end
    if #ranking == 0 then
        return { status = "no_senses", fallback_reason = "no_senses" }
    end
    if policy == "default" then
        return { status = "baseline" }
    end
    if policy == "confidence" then
        return Policy.select(ranking, config)
    end
    local best = ranking[1]
    for index = 2, #ranking do
        local candidate = ranking[index]
        if candidate.score ~= best.score then break end
        if candidate.sense_id < best.sense_id then best = candidate end
    end
    local second = ranking[2] and ranking[2].score or 0
    return {
        status = "selected",
        sense_id = best.sense_id,
        gloss = best.gloss,
        confidence = best.score - second,
    }
end

-- Return whether the captured occurrence is a scoring opportunity. The
-- ordinal comes from the complete baseline-painted page before sampling.
function Dispatch.admit(case, limits)
    local ordinal = case.baseline_ordinal
    assert(type(ordinal) == "number" and ordinal >= 1 and ordinal == math.floor(ordinal),
        "baseline_ordinal must be a positive integer")
    local cap = (limits and limits.max_scores_per_page) or Dispatch.MAX_SCORES_PER_PAGE
    assert(type(cap) == "number" and cap >= 0 and cap == math.floor(cap),
        "max_scores_per_page must be a non-negative integer")
    local eligible = ordinal <= cap
    if case.cap_eligible ~= nil and case.cap_eligible ~= eligible then
        error(("capture cap_eligible disagrees with baseline_ordinal for %s")
            :format(tostring(case.candidate_id)))
    end
    if not eligible then return false, "overflow" end
    return true
end

local function explicit_fit(spec, text, limits)
    if type(spec) == "function" then
        -- A renderer callback is evaluated for this exact candidate text.
        local ok, result = pcall(spec, text)
        if not ok then return false, "fit_unmeasurable" end
        if result == true then return true end
        if result == false then return false, "fit" end
        return false, "fit_evidence_invalid"
    end
    -- A bare numeric width has no candidate binding: it cannot prove that
    -- this exact replacement was measured. Reject it even when a maximum
    -- width is configured; use a candidate-bound table or oracle instead.
    if type(spec) == "number" then
        return false, "fit_evidence_unbound"
    end
    if type(spec) == "table" then
        local verdict, bound
        if spec.gloss ~= nil or spec.fit_gloss ~= nil then
            bound = clean(spec.gloss or spec.fit_gloss)
            if bound ~= text then return false, "fit_evidence_mismatch" end
            verdict = spec.ok
            if verdict == nil then verdict = spec.fit end
        elseif spec[text] ~= nil then
            -- Candidate-text-keyed verdict; cannot authorize another gloss.
            verdict = spec[text]
            bound = text
        else
            return false, "fit_evidence_unbound"
        end
        if bound ~= text then return false, "fit_evidence_mismatch" end
        if verdict == false then return false, spec.reason or "fit" end
        if verdict == true then
            if spec.width ~= nil then
                if type(spec.width) ~= "number" or spec.width ~= spec.width
                    or spec.width == math.huge or spec.width == -math.huge then
                    return false, "fit_evidence_invalid"
                end
                if limits.max_width ~= nil and spec.width > limits.max_width then
                    return false, "unfit"
                end
            end
            return true
        end
        if spec.width ~= nil then return false, "fit_evidence_unbound" end
        return false, spec.reason or "fit_unmeasurable"
    end
    -- Bare booleans, nil, and generic {ok=true}/{fit=true}/{width=...}
    -- tables are not bound to this candidate.
    return false, "fit_evidence_unbound"
end

-- Fit is deliberately separate from scoring: the batch path can always apply
-- byte limits, while the native path may additionally supply a real/synthetic
-- measurement or a precomputed fit verdict.
function Dispatch.fit(gloss, baseline_gloss, limits, fit_spec)
    limits = limits or {}
    local text = clean(gloss)
    if text == "" or text:find("%z") then return false, "unfit", false end
    local configured = tonumber(limits.max_hint_bytes) or Dispatch.MAX_HINT_BYTES
    local max_bytes = math.min(configured, Dispatch.MAX_HINT_BYTES)
    if #text > max_bytes then return false, "unfit", false end
    if text:find("%.%.%.$") or text:find("…$") then return false, "unfit", false end

    local spec = fit_spec
    if spec == nil then spec = limits.fit_result end
    if spec == nil and type(limits.fit) == "function" then spec = limits.fit end
    if spec == nil then
        -- Byte checks alone cannot prove the hint will be painted.
        return false, "fit", false
    end
    local ok, reason = explicit_fit(spec, text, limits)
    if ok == nil then
        return false, "fit_evidence_invalid", false
    end
    return ok, reason or (ok and "fit_ok" or "fit"), true
end

-- The single source of truth for the gloss a user would actually see.
function Dispatch.emit(outcome, baseline_gloss, limits, fit_spec)
    local baseline = clean(baseline_gloss)
    local row = {
        status = "baseline",
        gloss = baseline,
        emitted_gloss = baseline,
        baseline_gloss = baseline,
        changed = false,
        painted = baseline ~= "",
    }
    if type(outcome) ~= "table" then
        row.status = "invalid_scores"
        row.fallback_reason = "invalid_scores"
        row.painted = true
        return row
    end
    if outcome.status == "selected" then
        local candidate = clean(outcome.gloss)
        row.sense_id = outcome.sense_id
        row.candidate_sense_id = outcome.sense_id
        row.candidate_gloss = outcome.gloss
        row.confidence = outcome.confidence
        row.fit_fallback = false
        if candidate == baseline then
            row.status = "selected"
            row.fallback_reason = "same_gloss"
            return row
        end
        local ok, reason, evidence = Dispatch.fit(candidate, baseline, limits, fit_spec)
        row.fit_evidence = evidence
        if not ok then
            row.status = "unfit"
            row.fallback_reason = "fit"
            row.fit_fallback = true
            row.fit_reason = reason
            return row
        end
        row.status = "selected"
        -- JSON cannot carry nil; empty string is the explicit no-fallback
        -- marker required by the downstream evaluator.
        row.fallback_reason = ""
        row.gloss = candidate
        row.emitted_gloss = candidate
        row.changed = true
        row.painted = candidate ~= ""
        return row
    end
    row.status = outcome.status or "invalid_scores"
    row.fallback_reason = outcome.fallback_reason or row.status
    row.confidence = outcome.confidence
    row.painted = true
    return row
end

local function finite_scores(scores)
    local safe, invalid = {}, false
    if type(scores) ~= "table" then return safe, true end
    for sense_id, score in pairs(scores) do
        if finite(score) then
            safe[sense_id] = score
        else
            invalid = true
        end
    end
    return safe, invalid
end

local function finite_ranking(ranking)
    local safe, invalid = {}, false
    if type(ranking) ~= "table" then return safe, true end
    for index, row in ipairs(ranking) do
        if type(row) == "table" and finite(row.score) then
            safe[index] = { sense_id = row.sense_id, gloss = row.gloss, score = row.score }
        else
            invalid = true
        end
    end
    return safe, invalid
end

-- Resolve per-occurrence overrides on top of the run-level context.
local function effective_case_config(ctx, case)
    local config = {}
    if type(ctx.config) == "table" then
        for key, value in pairs(ctx.config) do config[key] = value end
    end
    for _, key in ipairs({ "window_tokens", "max_bytes", "k1", "b" }) do
        if case[key] ~= nil then config[key] = case[key] end
    end
    if config.surface == nil then config.surface = case.surface end
    return config
end

-- Score one already-prepared occurrence. Both runners converge here.
function Dispatch.run_prepared(ctx, case, entry, prepared, content)
    if type(prepared) ~= "table" or prepared.status ~= "ready" then
        local status = type(prepared) == "table" and prepared.status or "no_context"
        return Dispatch.fallback(case, status, status, {
            method = ctx.method,
            policy = ctx.policy,
            fit_basis = ctx.fit_basis,
            window_text = type(prepared) == "table" and prepared.window_text or "",
            window_bytes = type(prepared) == "table" and prepared.window_bytes or 0,
            truncated = type(prepared) == "table" and prepared.truncated or false,
            unsupported_tokens = type(prepared) == "table" and prepared.unsupported_tokens or 0,
            candidate_lemma = case.candidate_lemma,
        })
    end
    if not content then
        content = Tokens.content(prepared, entry.key, effective_case_config(ctx, case))
    end
    local scorer = ctx.scorers and ctx.scorers[ctx.method]
    if type(scorer) ~= "function" then
        error("Unknown v2 scoring method: " .. tostring(ctx.method))
    end
    local raw = scorer(content, entry)
    if type(raw) ~= "table" then
        return Dispatch.fallback(case, "invalid_scores", "invalid_scores", {
            method = ctx.method, policy = ctx.policy, fit_basis = ctx.fit_basis,
        })
    end
    if raw.status ~= "scored" then
        local status = raw.status or "invalid_scores"
        return Dispatch.fallback(case, status, raw.fallback_reason or status, {
            method = ctx.method,
            policy = ctx.policy,
            fit_basis = ctx.fit_basis,
            scores = finite_scores(raw.scores),
            ranking = finite_ranking(raw.ranking),
            context_tokens = raw.context_tokens or 0,
            pos_inferred = raw.pos_inferred,
            window_text = prepared.window_text,
            window_bytes = prepared.window_bytes,
            truncated = prepared.truncated,
            candidate_lemma = case.candidate_lemma,
        })
    end
    case.unsupported_tokens = prepared.unsupported_tokens or content.unsupported_tokens or 0
    local outcome = Dispatch.select(ctx.policy, raw.ranking, ctx.thresholds)
    local safe_scores, scores_invalid = finite_scores(raw.scores)
    local safe_ranking, ranking_invalid = finite_ranking(raw.ranking)
    -- Renderer-derived evidence from the caller takes precedence over any
    -- generic per-case flag. A fit verdict is specific to candidate text.
    local fit_result = ctx.fit_result
    if fit_result == nil then fit_result = case.fit_result end
    local row = Dispatch.emit(outcome, case.baseline_gloss, ctx.limits, fit_result)
    if outcome.diagnostic or scores_invalid or ranking_invalid then
        row.score_diagnostic = outcome.diagnostic or "nonfinite_score"
        row.scores = safe_scores
        row.ranking = safe_ranking
    else
        row.scores = safe_scores
        row.ranking = safe_ranking
    end
    row.candidate_id = case.candidate_id
    row.case_id = case.candidate_id
    row.candidate_lemma = case.candidate_lemma
    row.page = case.page
    row.baseline_ordinal = case.baseline_ordinal
    row.cap_eligible = case.cap_eligible
    row.method = ctx.method
    row.policy = ctx.policy
    row.fit_basis = ctx.fit_basis
    row.context_tokens = raw.context_tokens or 0
    row.unsupported_tokens = case.unsupported_tokens
    row.pos_inferred = raw.pos_inferred
    row.window_text = prepared.window_text
    row.window_bytes = prepared.window_bytes
    row.truncated = prepared.truncated
    return row
end

-- Resolve only explicit aliases declared by the inventory. An alias points at
-- a canonical inventory entry; it must never merge two headwords' senses.
function Dispatch.lookup_entry(data, surface, lemma)
    local requested = lemma or surface
    local canonical = requested
    if type(data) == "table" and type(data.aliases) == "table" then
        local alias = data.aliases[surface] or data.aliases[requested]
        if alias then
            canonical = alias
            -- Follow only explicitly declared chains, never arbitrary forms.
            local seen = { [surface] = true, [requested] = true, [alias] = true }
            while data.aliases[canonical] and not seen[data.aliases[canonical]] do
                canonical = data.aliases[canonical]
                seen[canonical] = true
            end
        end
    end
    local entry = Lesk.lookup(data, surface, canonical)
    if entry then
        return entry, canonical
    end
    return nil, canonical
end

-- One-case pipeline used by batch and native: admission precedes every lookup,
-- context extraction and scoring operation.
function Dispatch.run_case(ctx, case, prepared)
    case.candidate_lemma = nil
    local admitted, reason = Dispatch.admit(case, ctx.limits)
    if not admitted then
        return Dispatch.fallback(case, reason, reason, {
            method = ctx.method,
            policy = ctx.policy,
            fit_basis = ctx.fit_basis,
            scores = {},
            ranking = {},
            context_tokens = 0,
        })
    end
    local entry, canonical = Dispatch.lookup_entry(ctx.data, case.surface, case.lemma)
    if not entry then
        return Dispatch.fallback(case, "no_senses", "no_lemma", {
            method = ctx.method,
            policy = ctx.policy,
            fit_basis = ctx.fit_basis,
        })
    end
    case.candidate_lemma = canonical
    if not prepared then
        prepared = Lesk.prepare(case.sentence, case.target_byte, effective_case_config(ctx, case))
    end
    if prepared.status ~= "ready" then
        return Dispatch.fallback(case, prepared.status, prepared.status, {
            method = ctx.method,
            policy = ctx.policy,
            fit_basis = ctx.fit_basis,
            window_text = prepared.window_text,
            window_bytes = prepared.window_bytes,
            truncated = prepared.truncated,
            unsupported_tokens = prepared.unsupported_tokens or 0,
        })
    end
    case.unsupported_tokens = prepared.unsupported_tokens or 0
    return Dispatch.run_prepared(ctx, case, entry, prepared)
end

-- Painted occurrence IDs. The dispatcher always retains a paintable baseline,
-- so an unfit or overflowing replacement cannot remove a neighboring hint.
function Dispatch.painted_ids(rows)
    local ids = {}
    for _, row in ipairs(rows) do
        if row.painted ~= false and type(row.gloss) == "string" and row.gloss ~= "" then
            ids[#ids + 1] = row.candidate_id
        end
    end
    return ids
end

function Dispatch.same_painted_ids(left, right)
    local a, b = Dispatch.painted_ids(left), Dispatch.painted_ids(right)
    if #a ~= #b then return false end
    local counts = {}
    for _, id in ipairs(a) do counts[id] = (counts[id] or 0) + 1 end
    for _, id in ipairs(b) do
        if not counts[id] then return false end
        counts[id] = counts[id] - 1
        if counts[id] < 0 then return false end
    end
    return true
end

return Dispatch