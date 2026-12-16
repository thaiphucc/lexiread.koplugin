local Definitions = require("lexiread/definitions")

local function find(rows, source, word)
    return Definitions.find(rows, source, word)
end

do
    local rows = {{
        dict = "en-en", word = "conundrum",
        definition = '<div style="color:#666666">/kəˈnʌn.dɹəm/</div><div><i>n.</i> '
            .. '<span style="color:#666666">1.</span> '
            .. '<b>brain-teaser, enigma, puzzle, riddle, crux</b> '
            .. '<span style="color:#666666">&mdash; A difficult question or riddle, especially one using a play on words in the answer.</span>'
            .. '<br/><i>&ldquo;an example&rdquo;</i></div>',
    }}
    local definition, hint = find(rows, "en-en", "conundrum")
    assert(hint and hint:find("A difficult question or riddle", 1, true), hint)
    assert(not hint:find("brain-teaser", 1, true), hint)
    assert(not hint:find("&mdash;", 1, true), hint)
    assert(not hint:find("&ldquo;", 1, true), hint)
    assert(definition:find("A difficult question", 1, true))
end

do
    local rows = {
        { dict = "en-en", word = "ostensible", definition = '<div><i>adj.</i> 1. apparent, seeming &mdash; appearing as such but not necessarily so</div>' },
        { dict = "en-en", word = "ostensibly", definition = '<div><i>adv.</i> 1. apparently, seemingly, on the face of it &mdash; from appearances alone</div>' },
    }
    local definition, hint = find(rows, "en-en", "ostensibly")
    assert(hint == "from appearances alone", hint)
    assert(definition:find("from appearances alone", 1, true))
    assert(not find({ rows[1] }, "en-en", "ostensibly"), "a fuzzy neighbour must not supply the definition")
end

do
    local rows = {{
        dict = "en-en", word = "conundrum",
        definition = '<div><i>n.</i> <b>riddle</b> &mdash; a difficult problem</div>',
    }}
    local definition, hint = find(rows, "en-en", "conundrums")
    assert(hint == "a difficult problem", hint)
    assert(definition:find("a difficult problem", 1, true))
end

do
    local rows = {{
        dict = "GCIDE Test", word = "bank",
        definition = '\nBanc \\Banc\\, Bancus \\Ban"cus\\, Bank \\Bank\\, n. [OF. banc, LL.\n'
            .. '   bancus. See {Bank}, n.]\n'
            .. '   A bench; a high seat, or seat of distinction or judgment; a\n'
            .. '   tribunal or court.\n'
            .. '   [1913 Webster]\n',
    }}
    local definition, hint = find(rows, "GCIDE Test", "bank")
    assert(hint == "A bench; a high seat, or seat of distinction or judgment", hint)
    assert(not hint:find("Banc", 1, true), hint)
    assert(definition == "A bench; a high seat, or seat of distinction or judgment; a tribunal or court.", definition)
end

do
    local rows = {{
        dict = "WordNet Test", word = "bank",
        definition = '\nbank\n    n 1: sloping land (especially the slope beside a body of water);\n'
            .. '         "they pulled the canoe up on the bank"; "he sat on the bank\n'
            .. '         of the river and watched the currents"\n'
            .. '    2: a financial institution that accepts deposits\n'
            .. '       [syn: {depository financial institution}, {bank}]\n',
    }}
    local definition, hint = find(rows, "WordNet Test", "bank")
    assert(hint == "sloping land (especially the slope beside a body of water)", hint)
    assert(not hint:find(";", 1, true), hint)
    assert(definition:find("sloping land", 1, true), definition)
    assert(not definition:find("a financial institution", 1, true), definition)
end

do
    local rows = {{
        dict = "GCIDE Test", word = "conundrum",
        definition = "1. A kind of riddle based upon some fanciful or fantastic\n"
            .. "      resemblance between things quite unlike; a puzzling\n"
            .. "      question, of which the answer is or involves a pun.\n"
            .. "      [1913 Webster]\n\n"
            .. "      Or pun ambiguous, or conundrum quaint. --J. Philips.\n"
            .. "      [1913 Webster]\n\n"
            .. "2. A question to which only a conjectural answer can be made.",
    }}
    local definition, hint = find(rows, "GCIDE Test", "conundrum")
    assert(hint == "A question to which only a conjectural answer can be made.", hint)
    assert(definition == hint)
end

do
    local rows = {{
        dict = "English", word = "conundrum",
        definition = "<b>conundrum</b><br/>1. A difficult problem.<br/>2. A riddle.",
    }}
    local definition, hint, entry = find(rows, "English", "conundrum")
    assert(hint == "A difficult problem.", hint)
    assert(definition == "A difficult problem.", definition)
    assert(entry:find("2. A riddle.", 1, true), "The full entry retains the additional sense")
end

do
    local rows = {
        { dictionary = "Other", dict = "Other", word = "conundrum", definition = "wrong source" },
        { dict = "English", word = "conundrum", definition = "<b>conundrum</b><br/>1. A difficult problem." },
    }
    local definition, hint = find(rows, "English", "conundrum")
    assert(hint == "A difficult problem.", hint)
    assert(not definition:find("wrong source", 1, true))
    assert(not find(rows, "Missing", "conundrum"))
end

do
    local rows = {{
        dict = "WordNet Test", word = "ostensibly",
        definition = '\nostensibly\n    adv 1: from appearances alone; "irrigation often produces bumper\n'
            .. '           crops from apparently desert land"; "the child is seemingly healthy"\n',
    }}
    local definition, hint = find(rows, "WordNet Test", "ostensibly")
    assert(hint == "from appearances alone", hint)
    assert(definition:find("from appearances alone", 1, true))
end

do
    local rows = {{
        dict = "en-en", word = "bank",
        definition = '<div><i>n.</i> <span>5.</span> <i>(countable)</i> '
            .. '<span>An institution where one can place and borrow money.</span></div>',
    }}
    local definition, hint = find(rows, "en-en", "bank")
    assert(hint == "An institution where one can place and borrow money.", hint)
    assert(definition:find("An institution", 1, true))
end

assert(not find({}, "English", "word"))
assert(not find({ { dict = "English", definition = "A thing." } }, "English", "word"),
    "a result without a headword must not be cached")
assert(not find({ { dict = "English", word = "word", no_result = true, definition = "A thing." } }, "English", "word"))
assert(not find({ { dict = "English", word = "worth", definition = "A thing of value." } }, "English", "word"))
do
    local rows = {{
        dict = "WordNet Test", word = "bank",
        definition = '\nbank\n    n 1: sloping land (especially the slope beside a body of water);\n'
            .. '         "they pulled the canoe up on the bank"; "he sat on the bank\n'
            .. '         of the river and watched the currents"\n'
            .. '    2: a financial institution that accepts deposits\n'
            .. '       [syn: {depository financial institution}, {bank}]\n',
    }}
    local senses = Definitions.senses(rows, "WordNet Test", "bank")
    assert(#senses >= 2, "Two numbered senses must produce candidates")
    assert(senses[1].id ~= senses[2].id, "Sense candidate ids must be distinct")
    assert(senses[1].id:match("^WordNet Test:1:%d+$"), senses[1].id)
    assert(senses[1].text:find("sloping land", 1, true), senses[1].text)
    assert(senses[2].text:find("financial institution", 1, true), senses[2].text)
    local land = assert(Definitions.selectSense(rows, "WordNet Test", "bank",
        "The canoe rested on the bank beside the water."))
    assert(land.id == senses[1].id and land.text:find("sloping land", 1, true))
    local finance = assert(Definitions.selectSense(rows, "WordNet Test", "bank",
        "The financial institution approved the loan."))
    assert(finance.id == senses[2].id and finance.text:find("financial institution", 1, true))
    assert(Definitions.selectSense(rows, "WordNet Test", "bank", "") == nil)
    local river = assert(Definitions.selectSense(rows, "WordNet Test", "bank",
        "They sat on the bank beside the river."),
        "Quoted example evidence must resolve river context")
    assert(river.text:find("sloping land", 1, true))
    assert(Definitions.selectSense(rows, "WordNet Test", "bank", "The bank was there.") == nil)
    assert(Definitions.find(rows, "WordNet Test", "bank") ~= nil,
        "Adding sense extraction must not change find()")
end

do
    local rows = {{
        dict = "Test", word = "date",
        definition = "\ndate\n    1: escort — a participant in a date\n"
            .. '       "his date never stopped talking"\n'
            .. "    2: the specified day of the month\n"
            .. '       "what is the date today?"\n',
    }}
    local senses = Definitions.senses(rows, "Test", "date")
    local escort = assert(Definitions.selectSense(rows, "Test", "date",
        "He went on a date with his escort."))
    assert(escort.text == "a participant in a date" and #senses >= 2)
end

assert(not find({ { dict = "Shorter Oxford", word = "argument", definition = "argument..." } }, "Shorter Oxford", "argument"),
    "A repeated headword must not become a Word Wise hint")
assert(not find({ { dict = "Shorter Oxford", word = "argument", definition = "argument" } }, "Shorter Oxford", "argument"),
    "An identical headword and gloss must not become a hint")
assert(not find({ { dict = "Shorter Oxford", word = "argument", definition = "argument: a reason given in proof or rebuttal" } }, "Shorter Oxford", "argument"),
    "A repeated headword with punctuation must not become a hint")
do
    local text = "An informal exchange of thoughts and feelings by spoken words between people."
    local definition, hint, entry = find({ { dict = "English", word = "conversation", definition = text } }, "English", "conversation")
    assert(definition == text, "A long complete definition must be available for Review")
    assert(not hint, "A truncated long dictionary line must not become a hint")
    assert(entry == text)
end

-- Mirror of lexiread-lexicon/tests/fixtures/hint_quality_cases.json.
-- The fixture and the Python validator share these claims; every case is
-- asserted individually so a rejection elsewhere cannot mask a miss.
local source_path = debug.getinfo(1, "S").source
local fixture_path = source_path:match("^@(.*[/\\])tests[/\\]definitions%.lua$")
    and source_path:gsub("^@(.+[/\\])tests[/\\]definitions%.lua$", "%1tests/fixtures/hint_quality_cases.json")
    or "tests/fixtures/hint_quality_cases.json"
local fixture_file = assert(io.open(fixture_path, "rb"), "cannot read " .. fixture_path)
local fixture = require("json").decode(fixture_file:read("*all"))
fixture_file:close()
assert(fixture and type(fixture.cases) == "table" and #fixture.cases > 0)

local function hintFromDefinition(word, gloss)
    local _, hint = find({ { dict = "English", word = word, definition = gloss } }, "English", word)
    return hint
end

for _, case in ipairs(fixture.cases) do
    local hint, code = Definitions.conciseHint(case.gloss, case.word)
    if case.reject then
        assert(hint == nil, case.id .. ": circular/invalid hint accepted: " .. tostring(hint))
        local matched = false
        for _, expected in ipairs(case.codes) do
            if code == expected then matched = true end
        end
        assert(matched, case.id .. ": expected one of [" .. table.concat(case.codes, ", ")
            .. "], got " .. tostring(code))
        if code == "E_DERIVATIONAL_CIRCULARITY" then
            assert(hintFromDefinition(case.word, case.gloss) == nil,
                case.id .. ": Definitions.find accepted the rejected hint")
        end
    else
        assert(hint == case.gloss, case.id .. ": expected " .. case.gloss
            .. ", got " .. tostring(hint) .. " (" .. tostring(code) .. ")")
        assert(code == nil, case.id .. ": unexpected code " .. tostring(code))
        assert(hintFromDefinition(case.word, case.gloss) == case.gloss,
            case.id .. ": Definitions.find did not preserve the valid hint")
    end
end

print("Definition tests passed")
