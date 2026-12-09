local Words = require("lexiread/words")
local History = require("lexiread/history")
local Lookup = require("lexiread/lookup")
local Definitions = require("lexiread/definitions")
local Context = require("lexiread/context")

assert(Words.key("  Very  Unlikely ") == "very unlikely")
assert(Words.key("won’t") == "won't")
assert(Words.key("mal\0formed") == "")

local encode = require("dump")
local first = { word = 'conundrum', book_title = 'A "quoted" book', time = 50 }
local second = { word = 'conundrum', book_title = 'A "quoted" book', time = 50 }
local third = { word = 'ubiquitous', book_title = 'Book B', time = 60 }
local snapshot = "LookupHistoryEntry" .. encode({ lookup_history = { first, second } })
local append = "LookupHistoryEntry" .. encode({ index = "lookup_history", data = { [3] = third } })
local rows = History.parse("-- KOReader history\n" .. snapshot .. "\n" .. append)
assert(#rows == 3 and rows[2].title == first.book_title and rows[3].word == third.word)
assert(#History.parse(snapshot .. "\nLookupHistoryEntry{[\"index\"]=\"lookup_history\"}") == 0)
assert(not pcall(History.parse, snapshot .. "\nos.execute('untrusted')"))
assert(not pcall(History.parse, "LookupHistoryEntry{[\"lookup_history\"]={"))

local highlight = { selected_text = { pos0 = "start", pos1 = "end", text = "conundrum" } }
local document = {
    file = "/books/name  with  spaces.epub",
    extendXPointersToSentenceSegment = function(_, a, b)
        assert(a == "start" and b == "end")
        return { text = "  This is a conundrum.  " }
    end,
}
local ui = { document = document, highlight = highlight, doc_props = { display_title = "Example" } }
local dictionary = { cleanSelection = function(_, word) return word end }
local event = Lookup.fromSelection(ui, dictionary, 100, "conundrum", true, highlight)
assert(event.excerpt == "This is a conundrum." and event.path == document.file and event.locator == "start")
assert(Lookup.fromInline(ui, 101, highlight.selected_text).excerpt == event.excerpt)
assert(not Lookup.fromSelection(ui, dictionary, 100, "conundrum", true, highlight, function() end))
assert(not Lookup.fromSelection(ui, dictionary, 100, "conundrum", true, nil))
assert(not Lookup.fromSelection(ui, dictionary, 100, "conundrum", true, {}))

local long_document = {
    file = "/books/long.epub",
    extendXPointersToSentenceSegment = function()
        return { text = "LexiRead Test Two Chapter 1 Another reader understood the conundrum immediately. "
            .. "Maps were ubiquitous in the room. LexiRead Test Two A new conundrum" }
    end,
}
local long_ui = {
    document = long_document, highlight = highlight,
    doc_props = { display_title = "LexiRead Test Two" },
    toc = { getTocTitleOfCurrentPage = function() return "Chapter 1" end },
}
local long_event = Lookup.fromSelection(long_ui, dictionary, 102, "conundrum", true, highlight)
assert(long_event.excerpt == "Another reader understood the conundrum immediately.", long_event.excerpt)
assert(long_event.title == "LexiRead Test Two" and long_event.chapter == "Chapter 1")


local austen = 'The room was quiet. Mr. Bingley said, “What a curious consequence!” Then he left.'
assert(Context.sentence(austen, "curious") == 'Mr. Bingley said, “What a curious consequence!”')
assert(Context.sentence('He stayed at No. 3. They were delighted.', "delighted") == "They were delighted.")
assert(Context.sentence("We spoke of fortune. There was no opportunity", "opportunity")
    == "There was no opportunity", "An old incomplete excerpt must still show the looked-up word")
assert(Context.preview("Every word has a place.", function(text) return #text <= 50 end)
    == "Every word has a place.")
assert(Context.preview("A gentleman was standing in the room.", function(text) return #text <= 22 end)
    == "A gentleman was…")
assert(Context.preview("Looooooooooooooooong word", function(text) return #text <= 12 end) == "…")

local entries = {
    { dictionary = "Other", dict = "Other", word = "conundrum", definition = "wrong source" },
    { dict = "English", word = "conundrum", definition = "<b>conundrum</b><br/>1. A difficult problem.<br/>2. A riddle." },
}
local definition, hint = Definitions.find(entries, "English", "conundrum")
assert(hint == "A difficult problem.", hint)
assert(definition == "A difficult problem.", definition)
assert(not Definitions.find(entries, "Missing", "conundrum"))
