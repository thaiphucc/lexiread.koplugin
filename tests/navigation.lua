local Navigation = require("lexiread/navigation")

assert(Navigation.status_label("tracked") == "Learning")
assert(Navigation.status_label("known") == "Known")
assert(Navigation.status_label("ignored") == "Hidden")

local state = {
    due = 2, waiting = 0, words = 12, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    history_imported = false, book_line_spacing = 150,
}
local root = Navigation.root(state)
assert(#root == 7, "Expected seven root rows, got " .. #root)
assert(root[1].id == "review" and root[1].text == "Review" and root[1].mandatory == "2 due")

local limited = Navigation.root({
    due = 0, waiting = 4, words = 12, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(limited[1].mandatory == "4 waiting", "A new-card limit must be visible with its count")
assert(root[2].id == "review_settings" and root[2].text == "Review settings")
assert(root[3].id == "words" and root[3].text == "My words" and root[3].mandatory == "12")
assert(root[4].id == "book" and root[4].text == "This book's lookups" and root[4].enabled)
assert(root[5].id == "wordwise" and root[5].text == "Word Wise" and root[5].mandatory == "On")
assert(root[6].id == "history" and root[6].text == "History and data")
assert(root[7].id == "about" and root[7].text == "About and updates")
assert(Navigation.menu_text(root[1]) == "Review (2 due)")
assert(Navigation.menu_text(root[3]) == "My words (12)")
assert(Navigation.menu_text(root[5]) == "Word Wise (On)")

local function byId(rows, id)
    for row_index, row in ipairs(rows or {}) do
        if row.id == id then return row end
    end
end
local wordwise = root[5].children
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
assert(byId(definitions.children, "hint_spacing").mandatory == "Comfortable")
assert(byId(definitions.children, "book_line_spacing").mandatory == "150%")
assert(Navigation.wordwise_enabled(state, "book_line_spacing"))
assert(Navigation.wordwise_enabled({ book_line_spacing = 150, overlay_enabled = 0 }, "book_line_spacing"))
assert(not Navigation.wordwise_enabled({ dictionary = "en-en" }, "book_line_spacing"))
assert(byId(wordwise, "threshold").mandatory == "3", "Minimum lookups affects marks and cards, not only definitions")
local contextual_row = byId(wordwise, "contextual_sense")
assert(contextual_row and contextual_row.text == "Contextual sense")
assert(contextual_row.mandatory == "Off", "Contextual sense must default to Off")
assert(contextual_row.help_text and contextual_row.help_text:find("sentence", 1, true),
    "Contextual sense must expose long-press help")
assert(Navigation.option("contextual_sense", 1).label == "Off")
assert(Navigation.option("contextual_sense", 2).label == "Show in lookup details")
assert(Navigation.option("contextual_sense", nil).value == "off")
assert(Navigation.option("contextual_sense", 2).value == "on")
assert(Navigation.contextual_sense_enabled(nil) == false)
assert(Navigation.contextual_sense_enabled(2) == true)
assert(Navigation.wordwise_enabled({ overlay_enabled = 0 }, "contextual_sense"),
    "Contextual sense settings remain reachable while Word Wise is off")
assert(byId(marks.children, "mark_words").checked)
assert(byId(marks.children, "mark_style").mandatory == "Underline")
local auto = byId(wordwise, "auto")
local auto_state = {
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    auto_hints = 1, auto_hint_min_band = 5, word_labels_available = true,
    auto_hint_selection = 1,
}
local auto = byId(Navigation.root(auto_state)[5].children, "auto")
assert(auto and auto.mandatory == "Advanced", "Automatic hints need a visible difficulty setting")
assert(byId(auto.children, "auto_show").checked)
assert(byId(auto.children, "auto_hint_min_band").text == "Word difficulty")
assert(byId(auto.children, "auto_hint_min_band").mandatory == "Advanced")
assert(byId(auto.children, "auto_hint_include_specialist").checked == true)
assert(byId(auto.children, "auto_line_density").mandatory == "2 hints per line")
local selection_row = byId(auto.children, "auto_hint_selection")
assert(selection_row and selection_row.text == "Word selection", "Word selection row must be native")
assert(selection_row.mandatory == "Off", "Off is the default and disables only the model")
assert(selection_row.help_text and selection_row.help_text:find("profile", 1, true),
    "Word selection must expose long-press help")
assert(Navigation.option("auto_hint_selection", 1).label == "Off")
assert(Navigation.option("auto_hint_selection", 2).label == "Experimental profile")
assert(Navigation.option("auto_hint_selection", 3).label == "Custom profile")
assert(Navigation.option("auto_hint_selection", nil).label == "Off")
assert(Navigation.option("auto_hint_selection", 2).value == "experimental")
assert(Navigation.option("auto_hint_selection", 3).value == "custom")
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", word_labels_available = false, overlay_hints = 1 }, "auto_hint_selection"),
    "Missing labels disable the profile row like other automatic controls")
local appearance = byId(definitions.children, "hint_appearance")
assert(byId(appearance.children, "hint_font") and Navigation.option("hint_font", 3).value == "smallinfont")
assert(byId(appearance.children, "hint_font_size") and Navigation.option("hint_font_size", 4).value == 20)
assert(byId(appearance.children, "hint_visual_style") and Navigation.option("hint_visual_style", 2).value == "plain")
assert(Navigation.wordwise_enabled(state, "auto_show"))
assert(byId(wordwise, "resume").checked)

local review_settings = root[2]
assert(review_settings.id == "review_settings")
local review_groups = review_settings.children
assert(review_groups == nil, "The root row is a navigation entry, not a group")
local review_model = Navigation.review_rows({
    review_new_per_day = 7, review_card_mode = 1,
    review_target_retention = 3, review_undo_depth = 2,
})
assert(#review_model == 4)
assert(review_model[1].mandatory == "20", "The daily plan summarizes the new-word limit")
assert(review_model[2].mandatory == "Show answer")
assert(review_model[3].mandatory == "90%")
assert(review_model[4].mandatory == "1")
local answer_rows = review_model[2].children
local seen = {}
for _, row in ipairs(answer_rows) do seen[row.id] = row end
assert(seen.review_dictionary and seen.review_show_context and seen.review_show_dictionary
    and seen.review_show_hint and seen.review_card_mode)
assert(seen.review_show_context.help_body:find("sentence", 1, true))

local history = root[6].children
assert(byId(history, "import").text == "Import KOReader history")
assert(byId(history, "import").enabled ~= false)
assert(byId(history, "build").text == "Build hints from earlier lookups")

local no_dictionary = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
local no_dictionary_definitions = byId(no_dictionary[5].children, "definitions")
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
assert(byId(imported[6].children, "import").text == "KOReader history imported")
assert(byId(imported[6].children, "import").enabled == false)
assert(not byId(history, "dictionary"), "The hint dictionary belongs under Word Wise")

local none = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = false, dictionary = "",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(none[1].mandatory == nil)
assert(none[2].mandatory == nil and none[2].enabled == nil)
assert(none[4].enabled == false and none[4].mandatory == "Open a book")
assert(none[5].mandatory == "Set up")
assert(byId(none[5].children, "dictionary").mandatory == "Choose")
assert(none[5].children)

local off = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = false, dictionary = "en-en",
    overlay_enabled = 0, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
})
assert(off[5].mandatory == "Off")
assert(byId(off[5].children, "definitions").mandatory == "Word Wise off")
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "show_hints"),
    "Master off disables page hints")
assert(not Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "mark_words"),
    "Master off disables word marks")
assert(Navigation.wordwise_enabled({ dictionary = "en-en", overlay_enabled = 0 }, "dictionary"),
    "The dictionary stays configurable while off")

local no_metadata = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    auto_hints = 1, auto_hint_min_band = 5, word_labels_available = false,
})
local no_metadata_auto = byId(no_metadata[5].children, "auto")
assert(no_metadata_auto.mandatory == "Word labels unavailable")
local without_metadata = { dictionary = "en-en", word_labels_available = false, overlay_hints = 1 }
assert(not Navigation.wordwise_enabled(without_metadata, "auto_show"))
assert(not Navigation.wordwise_enabled(without_metadata, "auto_hint_min_band"))
assert(Navigation.wordwise_enabled(without_metadata, "show_hints"),
    "Missing labels must not disable manual hints")

local auto_off = Navigation.root({
    due = 0, waiting = 0, words = 0, has_document = true, dictionary = "en-en",
    overlay_enabled = 1, overlay_hints = 1, overlay_underline = 1,
    hint_position = 1, threshold = 3, mark_style = 1, reopen_known = 1,
    auto_hints = 0, auto_hint_min_band = 5, word_labels_available = true,
})
assert(byId(auto_off[5].children, "auto").mandatory == "Off")
local auto_off_show = byId(byId(auto_off[5].children, "auto").children, "auto_show")
assert(auto_off_show.checked == false)
assert(byId(auto_off[5].children, "auto").mandatory == "Off")
assert(Navigation.wordwise_group_state({
    overlay_enabled = 1, overlay_hints = 1, dictionary = "en-en",
    auto_hints = 1, auto_hint_min_band = 5, word_labels_available = true,
    auto_hint_selection = 1,
}, "auto") == "Advanced")

local row = Navigation.library_row({ label = "conundrum", lookup_count = 10, status = "known" })
assert(row.text == "conundrum" and row.mandatory == "10 lookups · Known", row.mandatory)

print("Navigation tests passed")
