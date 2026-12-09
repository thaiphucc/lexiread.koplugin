local Hints = require("lexiread/hints")
local HintQuality = require("lexiread/hint_quality")
local Store = require("lexiread/store")
local sqlite = require("lua-ljsqlite3/init")

local root = arg and arg[1] or "."
local db_path = os.getenv("LEXIREAD_HINT_GLOSSARY") or (root .. "/lexiread.koplugin/lexiread-hints.db")
local db = assert(sqlite.open(db_path))
local stmt = assert(db:prepare("SELECT word, short_def FROM entries;"))
local values, names = {}, {}
local total = 0
while stmt:step(values, names) do
    total = total + 1
    local code = HintQuality.code(values[1], values[2])
    assert(code == nil, values[1] .. ": " .. tostring(code) .. ": " .. values[2])
end
stmt:close()
assert(total == 54665, "Bundled glossary coverage regressed: " .. total)
local exact_stmt = assert(db:prepare("SELECT count(*) FROM entry_exact;"))
local exact_values, exact_names = {}, {}
exact_stmt:step(exact_values, exact_names)
assert(tonumber(exact_values[1]) == total, "entry_exact must match entries")
exact_stmt:close()
db:close()
assert(Hints.lookup("carpool") == "to travel together in a shared car")
assert(Hints.lookup("jailbait") == "slang: a sexually attractive underage person")
assert(Hints.lookup("malapropism") == "a comic misuse of a similar-sounding word")
assert(Hints.lookup("coypu") == "an aquatic South American rodent bred for its fur")
assert(Hints.lookup("regarding") == "on the subject of")
assert(HintQuality.code("distribution", "the act of distributing") == "E_DERIVATIONAL_CIRCULARITY")
assert(Hints.lookup("distribution") == "the process of giving something out to people")

assert(Hints.lookup("conundrum"), "Bundled glossary must contain a useful test word")
assert(Hints.lookup("argument") == "a reason for a claim / a disagreement")
assert(Hints.lookup("ARGUMENT") == "a reason for a claim / a disagreement")
assert(Hints.lookup("abandon") == "leave behind / give up; lack of restraint")
assert(Hints.lookup("ampersand") == 'the "&" symbol')

local db = Store.open(sqlite, ":memory:", 100)
db:setSetting("lookup_threshold", 2)
db:setSetting("hint_dictionary", Hints.SOURCE)
assert(db:recordReadingLookup{ word = "conundrum", time = 101, path = "/b.epub", title = "Book", chapter = "", excerpt = "", locator = "" })
assert(db:recordReadingLookup{ word = "conundrum", time = 102, path = "/b.epub", title = "Book", chapter = "", excerpt = "", locator = "" })
assert(db:getWord("conundrum").lookup_count == 2)
assert(not db:wordDefinition("conundrum", Hints.SOURCE))
local hint = assert(Hints.lookup("conundrum"))
db:saveDefinition("conundrum", Hints.SOURCE, hint, hint)
assert(db:wordDefinition("conundrum", Hints.SOURCE) == hint)
db:createEligibleCards(2, Hints.SOURCE, 103)
local due = db:dueCards(103, 0, 20, 10)
assert(#due == 1 and due[1].key == "conundrum" and due[1].definition == hint)
db:close()
Hints.close()
print("Hints tests passed")
