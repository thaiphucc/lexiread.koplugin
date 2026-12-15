local ok_logger, logger = pcall(require, "logger")
if not ok_logger or not logger or not logger.warn then
    package.loaded["logger"] = { warn = function() end, dbg = function() end, info = function() end, err = function() end }
end
local HintSelection = require("lexiread/hint_selection")
local AutoHints = require("lexiread/auto_hints")

local function profile(overrides)
    local value = {
        schema = 1,
        kind = "logistic_l2",
        version = "unit-v1",
        feature_order = HintSelection.FEATURE_ORDER,
        mean = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },
        scale = { 1, 1, 1, 1, 1, 1, 1, 1, 1, 1 },
        weights = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },
        intercept = 0.0,
        threshold = 0.5,
    }
    for key, value_override in pairs(overrides or {}) do value[key] = value_override end
    return value
end

local function row(overrides, blank)
    local value = blank and {} or {
        canonical = "word", band = 5, specialist = 0, cefr = 4,
        zipf_x100 = 300, l2_accuracy = 0.8, l2_nobs = 200,
        form_zipf_x100 = nil, form_l2_accuracy = nil, form_l2_nobs = nil,
    }
    for key, value_override in pairs(overrides or {}) do value[key] = value_override end
    return value
end

-- Threshold boundary selects exactly at equality.
do
    local valid = assert(HintSelection.validate(profile()))
    local score, selected = HintSelection.decide(row(), valid)
    assert(math.abs(score - 0.5) < 1e-12, "zero-weight score must be 0.5")
    assert(selected, "score equal to threshold must be selected")
    local strict = profile({ threshold = 0.5000001 })
    local _, rejected = HintSelection.decide(row(), strict)
    assert(not rejected, "score just below threshold must be rejected")
end

-- Missing evidence is imputed at the training mean (z=0) plus missing flag.
do
    local withMissing = profile({
        mean = { 0, 3, 0, 0, 0, 0, 0, 0, 0, 0 },
        scale = { 1, 1, 1, 1, 1, 1, 1, 1, 1, 1 },
        weights = { 0, 1, 0, 0, 0, 0, 0, 0, 0, 0 },
        intercept = -0.2,
    })
    local present = HintSelection.score(row({ zipf_x100 = 300 }), withMissing)
    local missing = HintSelection.score(row({ band = 5, specialist = 0 }, true), withMissing)
    assert(present and missing, "scores must be finite")
    assert(math.abs(present - missing) < 1e-12,
        "missing numeric evidence must be imputed at the mean, not treated as zero frequency")
    local features = assert(HintSelection.extractFeatures(row({ band = 5 }, true)))
    assert(features.missing_zipf == 1 and features.missing_cefr == 1
        and features.missing_l2_accuracy == 1 and features.missing_l2_nobs == 1)
end

-- Form-specific evidence overrides the entry fallback when present.
do
    local features = assert(HintSelection.extractFeatures(row({
        zipf_x100 = 400, form_zipf_x100 = 250,
        l2_accuracy = 0.9, form_l2_accuracy = 0.6,
        l2_nobs = 300, form_l2_nobs = 50,
    })))
    assert(math.abs(features.zipf - 2.5) < 1e-12)
    assert(math.abs(features.l2_accuracy - 0.6) < 1e-12)
    assert(math.abs(features.l2_nobs_log - math.log(51)) < 1e-12)
    assert(HintSelection.extractFeatures({ band = 5.5 }) == nil, "fractional bands are rejected")
    assert(HintSelection.extractFeatures({}) == nil, "missing band cannot be scored")
end

-- Invalid profiles are rejected: size, schema, finite values, feature order.
do
    local bad = {
        { profile({ schema = 9 }) },
        { profile({ kind = "baseline" }) },
        { profile({ feature_order = { "band" } }) },
        { profile({ feature_order = { "zipf", "band", "cefr", "l2_accuracy", "l2_nobs_log", "specialist", "missing_zipf", "missing_cefr", "missing_l2_accuracy", "missing_l2_nobs" } }) },
        { profile({ weights = { 0, 0, 0, 0, 0, 0, 0, 0, 0 } }) },
        { profile({ weights = { 0 / 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 } }) },
        { profile({ mean = { math.huge, 0, 0, 0, 0, 0, 0, 0, 0, 0 } }) },
        { profile({ scale = { 0, 1, 1, 1, 1, 1, 1, 1, 1, 1 } }) },
        { profile({ intercept = 0 / 0 }) },
        { profile({ threshold = 1.2 }) },
        { profile({ words = { "leak" } }) },
    }
    for index, case in ipairs(bad) do
        local validated, err = HintSelection.validate(case[1])
        assert(validated == nil and type(err) == "string", "invalid profile case " .. index .. " must fail")
    end
    local missing, err = HintSelection.loadFile("/tmp/lexiread-no-such-profile.json")
    assert(missing == nil and err == "profile file is missing")
    local tmp = os.tmpname()
    local file = assert(io.open(tmp, "wb"))
    file:write(string.rep(" ", HintSelection.MAX_PROFILE_BYTES + 1))
    file:close()
    local oversize, size_err = HintSelection.loadFile(tmp)
    assert(oversize == nil and size_err == "profile_size")
    os.remove(tmp)
end

-- Profile lookup: custom profiles only load from the settings directory;
-- experimental may load the settings copy before a bundled copy.
do
    local root = os.tmpname()
    os.remove(root)
    local dir = root .. "-settings"
    local ok = os.execute and true
    local plugin_root = root .. "-plugin"
    local settings = {
        experimental = "lexiread-hint-preset.json",
        custom = "lexiread-hint-profile.json",
    }
    assert(HintSelection.profilePath("custom", plugin_root, dir) == dir .. "/" .. settings.custom)
    assert(HintSelection.profilePath("experimental", plugin_root, dir) == plugin_root .. "/" .. settings.experimental,
        "without a settings copy the bundled experimental path is used")
    assert(HintSelection.profilePath("unknown", plugin_root, dir) == nil)
    local profile = profile()
    local has_json, json = pcall(require, "json")
    local function write(path, content)
        local parent = path:match("^(.*)[/\\][^/\\]+$")
        if parent then os.execute("mkdir -p '" .. parent .. "'") end
        local handle = assert(io.open(path, "wb"))
        handle:write(content)
        handle:close()
    end
    if has_json and json and json.encode then
        local custom_path = HintSelection.profilePath("custom", plugin_root, dir)
        write(custom_path, json.encode(profile))
        local loaded, err = HintSelection.load("custom", plugin_root, dir)
        assert(loaded and not err and loaded.threshold == 0.5)
    end
end

-- AutoHints.classify remains mandatory in every mode: a high model score
-- cannot admit a row below Word difficulty or a blocklisted specialist.
do
    local acceptAll = profile({ intercept = 20, threshold = 0.5 })
    assert(HintSelection.decide(row({ band = 4 }), acceptAll), "model alone would accept band 4")
    assert(HintSelection.apply(row({ band = 4 }), { min_band = 5, include_specialist = 1 }, acceptAll) == nil,
        "Word difficulty must still block the row after model scoring")
    assert(HintSelection.apply(row({ band = 6, specialist = 1 }), { min_band = 5, include_specialist = 0 }, acceptAll) == nil,
        "Specialist filter must still block the row after model scoring")
    local accepted = HintSelection.apply(row({ band = 5 }), { min_band = 5, include_specialist = 1 }, acceptAll)
    assert(accepted and accepted.allowed and accepted.score and accepted.score > 0.9)
    assert(AutoHints.classify(row({ band = 5 }), { min_band = 5, include_specialist = 1 }))
end

print("Hint selection model tests passed")
