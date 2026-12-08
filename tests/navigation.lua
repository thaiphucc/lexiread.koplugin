local Navigation = require("lexiread/navigation")

assert(Navigation.status_label("tracked") == "Learning")
assert(Navigation.status_label("known") == "Known")
assert(Navigation.status_label("ignored") == "Hidden")

local state = {
    due = 2, waiting = 0, words = 12, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    history_imported = false,
}
local root = Navigation.root(state)
assert(#root == 6, "Expected six root rows, got " .. #root)
assert(root[1].id == "review" and root[1].text == "Review" and root[1].mandatory == "2 due")

local limited = Navigation.root({
    due = 0, waiting = 4, words = 12, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(limited[1].mandatory == "4 waiting", "A new-card limit must be visible with its count")
assert(root[2].id == "words" and root[2].text == "My words" and root[2].mandatory == "12")
assert(root[3].id == "book" and root[3].text == "This book's lookups" and root[3].enabled)
assert(root[4].id == "wordwise" and root[4].text == "Word Wise" and root[4].mandatory == "On")
assert(root[5].id == "history" and root[5].text == "History and data")
assert(root[6].id == "about" and root[6].text == "About and updates")
assert(Navigation.menu_text(root[1]) == "Review (2 due)")
assert(Navigation.menu_text(root[2]) == "My words (12)")
assert(Navigation.menu_text(root[4]) == "Word Wise (On)")

local function byId(rows, id)
    for row_index, row in ipairs(rows or {}) do
        if row.id == id then return row end
    end
end
local wordwise = root[4].children
local definitions = byId(wordwise, "definitions")
local marks = byId(wordwise, "marks")
assert(definitions and definitions.mandatory == "On", "Definitions must be a native group")
assert(marks and marks.mandatory == "On", "Marks must be a native group")
assert(byId(wordwise, "show_wordwise").checked)
assert(Navigation.wordwise_enabled(state, "show_hints"))
assert(Navigation.wordwise_enabled(state, "position"))
assert(Navigation.wordwise_enabled(state, "mark_style"))
assert(byId(wordwise, "dictionary").text == "Definition dictionary")
assert(byId(wordwise, "dictionary").mandatory == "en-en")
assert(byId(definitions.children, "show_hints").checked)
assert(byId(definitions.children, "position").mandatory == "Above")
assert(byId(wordwise, "threshold").mandatory == "3", "Minimum lookups affects marks and cards, not only definitions")
assert(byId(marks.children, "mark_words").checked)
assert(byId(marks.children, "mark_style").mandatory == "Underline")
assert(byId(wordwise, "resume").checked)

local history = root[5].children
assert(byId(history, "import").text == "Import KOReader history")
assert(byId(history, "import").enabled ~= false)
assert(byId(history, "build").text == "Build hints from earlier lookups")

local no_dictionary = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
local no_dictionary_definitions = byId(no_dictionary[4].children, "definitions")
assert(no_dictionary_definitions.mandatory == "Choose a dictionary")
assert(not Navigation.wordwise_enabled({ dictionary = "", overlay_enabled = 1, overlay_hints = 1 }, "show_hints"), "Hints cannot work without a dictionary")
assert(not Navigation.wordwise_enabled({ dictionary = "", overlay_enabled = 1, overlay_hints = 1 }, "position"), "Position cannot work without a dictionary")
assert(Navigation.wordwise_enabled({ dictionary = "", overlay_enabled = 1 }, "dictionary"))

local no_marks = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 0,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 1, overlay_underline = 0 }, "mark_style"),
    "Mark style cannot work when marks are off")

local imported = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    history_imported = true,
})
assert(byId(imported[5].children, "import").text == "KOReader history imported")
assert(byId(imported[5].children, "import").enabled == false)
assert(not byId(history, "dictionary"), "The hint dictionary belongs under Word Wise")

local none = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = false, dictionary = "",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(none[1].mandatory == nil)
assert(none[2].mandatory == nil and none[2].enabled == nil)
assert(none[3].enabled == false and none[3].mandatory == "Open a book")
assert(none[4].mandatory == "Set up")
assert(byId(none[4].children, "dictionary").mandatory == "Choose")
assert(none[5].children)

local off = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = false, dictionary = "en-en",
    overlay_enabled = 0, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(off[4].mandatory == "Off")
assert(byId(off[4].children, "definitions").mandatory == "Word Wise off")
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "show_hints"),
    "Master off disables page hints")
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "mark_words"),
    "Master off disables word marks")
assert(Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "dictionary"),
    "The dictionary stays configurable while off")

local row = Navigation.library_row({ label = "conundrum", lookup_count = 10, status = "known" })
assert(row.text == "conundrum" and row.mandatory == "10 lookups · Known", row.mandatory)

print("Navigation tests passed")
