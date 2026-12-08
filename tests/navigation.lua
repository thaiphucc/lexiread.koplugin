local Navigation = require("lexiread/navigation")

assert(Navigation.status_label("tracked") == "Learning")
assert(Navigation.status_label("known") == "Known")
assert(Navigation.status_label("ignored") == "Hidden")

local state = {
    due = 2, words = 12, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    history_imported = false,
}
local root = Navigation.root(state)
assert(#root == 5, "Expected five root rows, got " .. #root)
assert(root[1].id == "review" and root[1].text == "Review" and root[1].mandatory == "2 due")
assert(root[2].id == "words" and root[2].text == "My words" and root[2].mandatory == "12")
assert(root[3].id == "book" and root[3].text == "This book's lookups" and root[3].enabled)
assert(root[4].id == "wordwise" and root[4].text == "Word Wise" and root[4].mandatory == "On")
assert(root[5].id == "history" and root[5].text == "History and data")
assert(Navigation.menu_text(root[1]) == "Review (2 due)")
assert(Navigation.menu_text(root[2]) == "My words (12)")
assert(Navigation.menu_text(root[4]) == "Word Wise (On)")

local function byId(rows, id)
    for _, row in ipairs(rows or {}) do
        if row.id == id then return row end
    end
end
local wordwise = root[4].children
assert(byId(wordwise, "show_wordwise").checked)
assert(byId(wordwise, "dictionary").text == "Hint dictionary")
assert(byId(wordwise, "dictionary").mandatory == "en-en")
assert(byId(wordwise, "show_hints").checked)
assert(byId(wordwise, "position").mandatory == "Above")
assert(byId(wordwise, "threshold").mandatory == "3")
assert(byId(wordwise, "mark_words").checked)
assert(byId(wordwise, "mark_style").mandatory == "Underline")
assert(byId(wordwise, "resume").checked)

local history = root[5].children
assert(byId(history, "import").text == "Import KOReader history")
assert(byId(history, "import").enabled ~= false)
assert(byId(history, "build").text == "Build hints from earlier lookups")

local imported = Navigation.root({
    due = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    history_imported = true,
})
assert(byId(imported[5].children, "import").text == "KOReader history imported")
assert(byId(imported[5].children, "import").enabled == false)
assert(not byId(history, "dictionary"), "The hint dictionary belongs under Word Wise")

local none = Navigation.root({
    due = 0, words = 0, has_document = false, dictionary = "",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(none[1].mandatory == nil)
assert(none[2].mandatory == nil)
assert(none[3].enabled == false and none[3].mandatory == "Open a book")
assert(none[4].mandatory == "Set up")
assert(byId(none[4].children, "dictionary").mandatory == "Choose")
assert(none[5].children)

local off = Navigation.root({
    due = 0, words = 0, has_document = false, dictionary = "en-en",
    overlay_enabled = 0, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(off[4].mandatory == "Off")

local row = Navigation.library_row({ label = "conundrum", lookup_count = 10, status = "known" })
assert(row.text == "conundrum" and row.mandatory == "10 · Known", row.mandatory)

print("Navigation tests passed")
