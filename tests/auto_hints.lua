local AutoHints = require("lexiread/auto_hints")

local function row(word, band, specialist)
    return { word = word, band = band, specialist = specialist or 0 }
end

local advanced = { min_band = 5, include_specialist = 1 }

assert(AutoHints.classify(row("conundrum", 6), advanced), "Band 6 is eligible at Advanced")
assert(AutoHints.classify(row("insulate", 5), advanced), "Band 5 is eligible at Advanced")
assert(not AutoHints.classify(row("bang", 4), advanced), "Band 4 is below Advanced")
assert(AutoHints.classify(row("core", 4), { min_band = 4, include_specialist = 1 }),
    "The user can lower the threshold")
assert(not AutoHints.classify(row("core", 4), { min_band = 5 }), "Threshold must apply")
assert(AutoHints.classify(row("stoichiometry", 6, 1), advanced), "Specialist is allowed by default")
assert(not AutoHints.classify(row("stoichiometry", 6, 1), { min_band = 5, include_specialist = 0 }),
    "Specialist cannot bypass the difficulty threshold")
assert(not AutoHints.classify(nil, advanced), "Missing labels are not eligible")
assert(not AutoHints.classify({}, advanced), "Missing band is not eligible")

print("Automatic hint policy tests passed")