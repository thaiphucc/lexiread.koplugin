local Metadata = require("lexiread/metadata")
Metadata.reset()
local data = assert(Metadata.load(), "The bundled Longman label database must load")
assert(data.meta.labels_only == "1", "Metadata must be label-only")
assert(data.meta.definitions == "none", "Metadata must not contain dictionary definitions")
assert(data.stats.entries == tonumber(data.meta.entries), "Entry count must be available without loading every row")
assert(data.stats.forms > data.stats.entries, "The form index must cover inflected surface forms")

local function entry(word)
    return assert(Metadata.lookup(nil, word), "Missing metadata for " .. word)
end

local abandon = entry("abandon")
assert(abandon.w_level == 3 and abandon.s_level == nil, "abandon must keep W3")
assert(abandon.communication == 2 and abandon.awl == 1)
assert(abandon.domain_all == 0, "A literary noun sense must not make abandon a domain word")
assert(abandon.labels:find("literary", 1, true))

local argument = entry("argument")
assert(argument.w_level == 1 and argument.s_level == 1 and argument.communication == 3)
assert(argument.labels:find("informal", 1, true))

local analysis = entry("analysis")
assert(analysis.w_level == 3 and analysis.s_level == 3 and analysis.awl == 1)

local entropy = entry("entropy")
assert(entropy.w_level == nil and entropy.s_level == nil)
assert(entropy.technical == 1 and entropy.domain_all == 1)

local conundrum = entry("conundrum")
assert(conundrum.w_level == nil and conundrum.communication == nil)
assert(conundrum.domain_all == 0)

local ubiquitous = entry("ubiquitous")
assert(ubiquitous.communication == 1 and ubiquitous.w_level == nil)

local row, canonical = Metadata.lookup(nil, "arguments")
assert(row and row.word == "argument" and canonical == "argument",
    "An inflected form must resolve to its metadata headword")
assert(Metadata.lookup(nil, "definitely-not-a-longman-word") == nil)
assert(Metadata.lookup(nil, "Argument"), "Lookup must be case-insensitive")
assert(select(2, Metadata.lookup(nil, "insulated")) == "insulate",
    "Inflected forms must resolve to the headword that carries the difficulty")
assert(select(2, Metadata.lookup(nil, "refutation")) == "refute",
    "Derived forms must resolve to their headword")

print("Metadata tests passed")
