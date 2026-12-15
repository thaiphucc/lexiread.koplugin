local logger = require("logger")

local HintSelection = {}
HintSelection.SCHEMA_VERSION = 1
HintSelection.MAX_PROFILE_BYTES = 65536
HintSelection.PROFILE_NAMES = {
    experimental = "lexiread-hint-preset.json",
    custom = "lexiread-hint-profile.json",
}
HintSelection.FEATURE_ORDER = {
    "band", "zipf", "cefr", "l2_accuracy", "l2_nobs_log",
    "specialist", "missing_zipf", "missing_cefr",
    "missing_l2_accuracy", "missing_l2_nobs",
}
local ALLOWED_KEYS = {
    schema = true, kind = true, version = true, feature_order = true,
    mean = true, scale = true, weights = true, intercept = true,
    threshold = true, training = true, privacy = true, license = true,
}

local function finiteNumber(value)
    if type(value) ~= "number" then return false end
    -- Reject NaN and +/-inf without depending on a LuaJIT-specific macro.
    if value ~= value then return false end
    if value == math.huge or value == -math.huge then return false end
    return true
end
HintSelection.finiteNumber = finiteNumber

local function numberOrNil(value)
    if value == nil then return nil end
    local number = tonumber(value)
    if finiteNumber(number) then return number end
    return nil
end

-- Keep exactly in sync with tools/hint_selection/model.py:extract_features.
function HintSelection.extractFeatures(row)
    if type(row) ~= "table" then return nil end
    local band = numberOrNil(row.band)
    if not band or band < 1 or band > 6 or band ~= math.floor(band) then return nil end
    local zipfX100 = numberOrNil(row.zipf_x100)
    local cefr = numberOrNil(row.cefr)
    local accuracy = numberOrNil(row.l2_accuracy)
    local nobs = numberOrNil(row.l2_nobs)
    local formZipf = numberOrNil(row.form_zipf_x100)
    local formAccuracy = numberOrNil(row.form_l2_accuracy)
    local formNobs = numberOrNil(row.form_l2_nobs)
    if formZipf then zipfX100 = formZipf end
    if formAccuracy then accuracy = formAccuracy end
    if formNobs then nobs = formNobs end
    local specialist = (row.specialist == 1 or row.specialist == true) and 1.0 or 0.0
    local hasNobs = nobs ~= nil and nobs >= 0
    local missingZipf = zipfX100 == nil and 1.0 or 0.0
    local missingCefr = cefr == nil and 1.0 or 0.0
    local missingAccuracy = accuracy == nil and 1.0 or 0.0
    local missingNobs = hasNobs and 0.0 or 1.0
    return {
        band = band,
        zipf = zipfX100 and (zipfX100 / 100.0) or nil,
        cefr = cefr,
        l2_accuracy = accuracy,
        l2_nobs_log = hasNobs and math.log(1.0 + nobs) or nil,
        specialist = specialist,
        missing_zipf = missingZipf,
        missing_cefr = missingCefr,
        missing_l2_accuracy = missingAccuracy,
        missing_l2_nobs = missingNobs,
    }
end

function HintSelection.scoreFeatures(features, profile)
    if type(features) ~= "table" then return nil end
    local order = profile.feature_order
    local mean, scale, weights = profile.mean, profile.scale, profile.weights
    local logit = profile.intercept
    for index = 1, #order do
        local name = order[index]
        local value = features[name]
        local center = mean[index]
        local spread = scale[index]
        if not finiteNumber(center) or not finiteNumber(spread) or spread <= 0
            or not finiteNumber(weights[index]) then
            return nil
        end
        local z = 0.0
        if value ~= nil then
            if not finiteNumber(value) then return nil end
            z = (value - center) / spread
        end
        logit = logit + weights[index] * z
    end
    if not finiteNumber(logit) then return nil end
    if logit >= 0 then
        return 1.0 / (1.0 + math.exp(-logit))
    end
    local expValue = math.exp(logit)
    return expValue / (1.0 + expValue)
end

function HintSelection.score(row, profile)
    local features = HintSelection.extractFeatures(row)
    if not features or type(profile) ~= "table" then return nil end
    local score = HintSelection.scoreFeatures(features, profile)
    if not finiteNumber(score) then return nil end
    return score
end

function HintSelection.decide(row, profile)
    local score = HintSelection.score(row, profile)
    if score == nil then return nil, false end
    return score, score >= profile.threshold
end

-- A model may only filter or rank after AutoHints.classify has accepted the
-- row. This wrapper keeps the mandatory order explicit for callers.
function HintSelection.apply(row, settings, profile)
    local AutoHints = require("lexiread/auto_hints")
    if not AutoHints.classify(row, settings) then return nil end
    if not profile then return { allowed = true } end
    local score, selected = HintSelection.decide(row, profile)
    if not selected then return nil end
    return { allowed = true, score = score }
end

local function isArray(value, length)
    if type(value) ~= "table" then return false end
    local count = 0
    for key in pairs(value) do
        if type(key) ~= "number" or key < 1 or key > length or key ~= math.floor(key) then
            return false
        end
        count = count + 1
    end
    return count == length
end

function HintSelection.validate(profile)
    if type(profile) ~= "table" then return nil, "profile must be a JSON object" end
    for key in pairs(profile) do
        if not ALLOWED_KEYS[key] then return nil, "unknown profile key: " .. tostring(key) end
    end
    if profile.schema ~= HintSelection.SCHEMA_VERSION then
        return nil, "unsupported schema"
    end
    if profile.kind ~= "logistic_l2" then
        return nil, "unsupported profile kind"
    end
    if type(profile.version) ~= "string" and type(profile.version) ~= "number" then
        return nil, "missing version"
    end
    if tostring(profile.version) == "" then return nil, "missing version" end
    if not isArray(profile.feature_order, #HintSelection.FEATURE_ORDER) then
        return nil, "feature_order has the wrong length"
    end
    for index, name in ipairs(HintSelection.FEATURE_ORDER) do
        if profile.feature_order[index] ~= name then
            return nil, "incompatible feature_order"
        end
    end
    local length = #HintSelection.FEATURE_ORDER
    for _, key in ipairs({ "mean", "scale", "weights" }) do
        local values = profile[key]
        if not isArray(values, length) then return nil, key .. " has the wrong length" end
        for index = 1, length do
            if not finiteNumber(values[index]) then
                return nil, key .. " contains a non-finite number"
            end
        end
    end
    for _, value in ipairs(profile.scale) do
        if value <= 0 then return nil, "scale must be positive" end
    end
    if not finiteNumber(profile.intercept) then return nil, "intercept must be finite" end
    if not finiteNumber(profile.threshold) or profile.threshold < 0 or profile.threshold > 1 then
        return nil, "threshold must be between 0 and 1"
    end
    return profile
end

function HintSelection.loadFile(path)
    if type(path) ~= "string" or path == "" then
        return nil, "profile path is empty"
    end
    local file = io.open(path, "rb")
    if not file then return nil, "profile file is missing" end
    local size = file:seek("end")
    file:seek("set", 0)
    if not size or size <= 0 or size > HintSelection.MAX_PROFILE_BYTES then
        file:close()
        return nil, "profile_size"
    end
    local content = file:read("*a")
    file:close()
    if not content then return nil, "profile cannot be read" end
    local ok, decoded = pcall(function() return require("json").decode(content) end)
    if not ok or type(decoded) ~= "table" then
        return nil, "profile_json"
    end
    return HintSelection.validate(decoded)
end

function HintSelection.exists(path)
    if type(path) ~= "string" or path == "" then return false end
    local file = io.open(path, "rb")
    if not file then return false end
    local size = file:seek("end")
    file:close()
    return size ~= nil and size > 0 and size <= HintSelection.MAX_PROFILE_BYTES
end

-- Profiles copied into KOReader's settings directory win; the experimental
-- preset may also be bundled with the plugin. Custom profiles never ship in
-- the plugin archive.
function HintSelection.profilePath(kind, plugin_root, settings_dir)
    local name = HintSelection.PROFILE_NAMES[kind]
    if not name then return nil end
    local settings_path = settings_dir and (settings_dir .. "/" .. name) or nil
    if kind == "custom" then
        return settings_path
    end
    if settings_path then
        local handle = io.open(settings_path, "rb")
        if handle then
            handle:close()
            return settings_path
        end
    end
    if plugin_root then
        return plugin_root .. "/" .. name
    end
    return settings_path
end

function HintSelection.load(kind, plugin_root, settings_dir, override_path)
    local path = override_path or HintSelection.profilePath(kind, plugin_root, settings_dir)
    if not path then return nil, "unknown profile" end
    return HintSelection.loadFile(path)
end

return HintSelection
