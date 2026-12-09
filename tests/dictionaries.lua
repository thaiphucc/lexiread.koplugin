local JSON = require("json")
local Definitions = require("lexiread/definitions")

local results_path, source, target = assert(arg[1]), assert(arg[2]), assert(arg[3])
local input = assert(io.open(results_path, "rb"))
local rows = JSON.decode(input:read("*all"))
input:close()
assert(rows and rows[1], "StarDict did not return an exact match for " .. target)
local definition, hint = Definitions.find(rows, source, target)
assert(definition and #definition > 0, "no usable definition from " .. source .. " for " .. target)
if hint then
    assert(not hint:find("[<>]"), "the hint retained raw markup")
    assert(not hint:find("[\r\n]"), "the hint spans more than one line")
end

local expected = {
    ["LexiRead Test English"] = {
        conundrum = "A difficult problem.",
        ostensibly = "Apparently true or intended.",
        ubiquitous = "Present almost everywhere.",
    },
    ["LexiRead Test HTML"] = {
        conundrum = "A difficult problem.",
        ostensibly = "Apparently true or intended.",
        ubiquitous = "Present almost everywhere.",
    },
    ["GNU GCIDE Test"] = {
        conundrum = "A question to which only a conjectural answer can be made.",
        ostensibly = "In an ostensible manner",
        ubiquitous = "Existing or being everywhere",
    },
    ["Princeton WordNet Test"] = {
        conundrum = "a difficult problem",
        ostensibly = "from appearances alone",
        ubiquitous = "being present everywhere at once",
    },
    ["en-en"] = {
        conundrum = "A difficult question or riddle",
        ostensibly = "from appearances alone",
        ubiquitous = "being present everywhere at once",
    },
}
local wanted = expected[source] and expected[source][target]
if wanted then
    assert(hint and hint:find(wanted, 1, true), source .. " / " .. target .. " hint: " .. tostring(hint))
end
print(source .. " / " .. target .. ": " .. (hint or "(Review only) " .. definition))
