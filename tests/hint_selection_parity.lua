-- Portable Lua parity check. Arguments are flattened numbers so the script
-- runs under plain lua5.1 in CI as well as KOReader's LuaJIT.
local root = assert(arg[1], "pass the repository root")
local ok_logger = pcall(require, "logger")
if not ok_logger or type(package.loaded["logger"]) ~= "table" then
    package.loaded["logger"] = { warn = function() end }
end
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path
local HintSelection = require("lexiread/hint_selection")
local featureCount = #HintSelection.FEATURE_ORDER
local index = 2
local function nextNumber()
    local value = arg[index]
    index = index + 1
    assert(value ~= nil and value ~= "", "missing parity argument at " .. tostring(index - 1))
    local number = tonumber(value)
    assert(number ~= nil, "invalid parity argument: " .. tostring(value))
    return number
end
local function nextOptional()
    local value = arg[index]
    index = index + 1
    if value == nil or value == "" or value == "nil" then return nil end
    return assert(tonumber(value), "invalid optional argument: " .. tostring(value))
end

local profile = {
    schema = 1, kind = "logistic_l2", version = "parity-v1",
    feature_order = HintSelection.FEATURE_ORDER,
    mean = {}, scale = {}, weights = {},
    intercept = nextNumber(), threshold = nextNumber(),
}
for i = 1, featureCount do profile.mean[i] = nextNumber() end
for i = 1, featureCount do profile.scale[i] = nextNumber() end
for i = 1, featureCount do profile.weights[i] = nextNumber() end
assert(HintSelection.validate(profile))

local rowCount = nextNumber()
local rows = {}
for rowIndex = 1, rowCount do
    local row = {
        band = nextOptional(),
        zipf_x100 = nextOptional(),
        cefr = nextOptional(),
        l2_accuracy = nextOptional(),
        l2_nobs = nextOptional(),
        specialist = nextOptional() or 0,
        form_zipf_x100 = nextOptional(),
        form_l2_accuracy = nextOptional(),
        form_l2_nobs = nextOptional(),
    }
    local score, selected = HintSelection.decide(row, profile)
    rows[#rows + 1] = { score = score, selected = selected and true or false }
end

-- Zero-weight boundary profile: score 0.5 selects exactly at threshold.
local boundary = {
    schema = 1, kind = "logistic_l2", version = "boundary-v1",
    feature_order = HintSelection.FEATURE_ORDER,
    mean = {}, scale = {}, weights = {}, intercept = 0.0, threshold = 0.5,
}
for i = 1, featureCount do
    boundary.mean[i] = 0.0
    boundary.scale[i] = 1.0
    boundary.weights[i] = 0.0
end
local boundaryScore, boundarySelected = HintSelection.decide({
    band = 5, specialist = 0, cefr = 4, zipf_x100 = 300, l2_accuracy = 0.8, l2_nobs = 200,
}, boundary)
for rowIndex, row in ipairs(rows) do
    print(string.format("row %d %.17g %s", rowIndex, row.score, row.selected and "true" or "false"))
end
print(string.format("boundary %.17g %s", boundaryScore, boundarySelected and "true" or "false"))
