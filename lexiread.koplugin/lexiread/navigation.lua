local T = require("ffi/util").template
local _ = require("gettext")
local N_ = _.ngettext

local Navigation = {}
local styles = { _("Underline"), _("Dotted underline"), _("Gray highlight") }
Navigation.HINT_SPACING = {
    { label = _("Compact"), gap = 1 },
    { label = _("Comfortable"), gap = 3 },
    { label = _("Wide"), gap = 6 },
}
Navigation.DEFAULT_HINT_SPACING = 2
Navigation.OPTIONS = {
    auto_hint_min_band = {
        { label = _("A1 and harder"), value = 1 },
        { label = _("A2 and harder"), value = 2 },
        { label = _("B1 and harder"), value = 3 },
        { label = _("B2 and harder"), value = 4 },
        { label = _("Advanced"), value = 5 },
        { label = _("Most difficult"), value = 6 },
        default = 5,
    },
    auto_line_density = {
        { label = _("1 hint per line"), value = 1 },
        { label = _("2 hints per line"), value = 2 },
        { label = _("3 hints per line"), value = 3 },
        default = 2,
    },
    auto_hint_selection = {
        { label = _("Off"), value = "off" },
        { label = _("Experimental profile"), value = "experimental" },
        { label = _("Custom profile"), value = "custom" },
        default = 1,
    },
    contextual_sense = {
        { label = _("Off"), value = "off" },
        { label = _("Show in lookup details"), value = "on" },
        default = 1,
    },
    review_new_per_day = {
        { label = _("Off"), value = 0 },
        { label = "1", value = 1 },
        { label = "2", value = 2 },
        { label = "3", value = 3 },
        { label = "5", value = 5 },
        { label = "10", value = 10 },
        { label = "20", value = 20 },
        { label = "30", value = 30 },
        { label = "50", value = 50 },
        { label = "100", value = 100 },
        { label = _("No limit"), value = -1 },
        default = 7,
    },
    review_day_start = {
        { label = _("Midnight"), value = 0 },
        { label = _("3 AM"), value = 3 },
        { label = _("4 AM"), value = 4 },
        { label = _("5 AM"), value = 5 },
        default = 1,
    },
    review_order = {
        { label = _("Due first"), value = 1 },
        { label = _("New words first"), value = 2 },
        { label = _("Oldest due first"), value = 3 },
        default = 1,
    },
    review_session_size = {
        { label = _("All due"), value = 0 },
        { label = "10", value = 10 },
        { label = "20", value = 20 },
        { label = "50", value = 50 },
        default = 1,
    },
    review_card_mode = {
        { label = _("Show answer"), value = 1 },
        { label = _("Recall first"), value = 2 },
        default = 1,
    },
    review_target_retention = {
        { label = "80%", value = 0.80 },
        { label = "85%", value = 0.85 },
        { label = "90%", value = 0.90 },
        { label = "95%", value = 0.95 },
        default = 3,
    },
    review_max_interval = {
        { label = _("30 days"), value = 30 },
        { label = _("90 days"), value = 90 },
        { label = _("1 year"), value = 365 },
        { label = _("10 years"), value = 3650 },
        { label = _("100 years"), value = 36500 },
        default = 5,
    },
    review_again_minutes = {
        { label = _("5 min"), value = 5 },
        { label = _("10 min"), value = 10 },
        { label = _("15 min"), value = 15 },
        { label = _("30 min"), value = 30 },
        default = 2,
    },
    review_undo_depth = {
        { label = _("Off"), value = 0 },
        { label = "1", value = 1 },
        { label = "3", value = 3 },
        { label = "5", value = 5 },
        default = 2,
    },
    hint_font = {
        { label = _("Sans serif"), value = "smallinfofont" },
        { label = _("Bold sans serif"), value = "smallinfofontbold" },
        { label = _("Monospace"), value = "smallinfont" },
        default = 1,
    },
    hint_font_size = {
        { label = _("Default") },
        { label = _("Small"), value = 12 },
        { label = _("Medium"), value = 16 },
        { label = _("Large"), value = 20 },
        default = 1,
    },
    hint_visual_style = {
        { label = _("Caret"), value = "caret" },
        { label = _("Plain text"), value = "plain" },
        default = 1,
    },
}

function Navigation.option(key, index)
    local options = Navigation.OPTIONS[key]
    return options[index] or options[options.default]
end

function Navigation.contextual_sense_enabled(index)
    return Navigation.option("contextual_sense", index).value == "on"
end

function Navigation.hint_spacing(index)
    return Navigation.HINT_SPACING[index] or Navigation.HINT_SPACING[Navigation.DEFAULT_HINT_SPACING]
end

local status_labels = {
    tracked = _("Learning"),
    known = _("Known"),
    ignored = _("Hidden"),
}

function Navigation.status_label(status)
    return status_labels[status] or status
end

function Navigation.menu_text(row)
    if row.mandatory and row.mandatory ~= "" then
        return T(_("%1 (%2)"), row.text, row.mandatory)
    end
    return row.text
end

function Navigation.library_row(row)
    local count = T(N_("%1 lookup", "%1 lookups", row.lookup_count), row.lookup_count)
    return {
        text = row.label,
        mandatory = T(_("%1 · %2"), count, Navigation.status_label(row.status)),
    }
end

function Navigation.wordwise_state(state)
    if not state.dictionary or state.dictionary == "" then return _("Set up") end
    if state.overlay_enabled == 0 then return _("Off") end
    return _("On")
end

function Navigation.wordwise_enabled(state, id)
    if id == "book_line_spacing" then return state.book_line_spacing ~= nil end
    if id == "show_wordwise" or id == "dictionary" or id == "resume"
        or id == "definitions" or id == "marks" or id == "auto"
        or id == "contextual_sense" then return true end
    if (state.overlay_enabled or 1) == 0 then return false end
    local dictionary = state.dictionary or ""
    if id == "show_hints" then return dictionary ~= "" end
    if id == "position" or id == "hint_spacing" or id == "hint_appearance" then
        return dictionary ~= "" and (state.overlay_hints or 1) ~= 0
    end
    if id == "mark_style" then return (state.overlay_underline or 1) ~= 0 end
    if id:match("^auto_") then
        return dictionary ~= "" and (state.overlay_hints or 1) ~= 0
            and state.word_labels_available ~= false
    end
    return true
end

function Navigation.wordwise_group_state(state, id)
    if (state.overlay_enabled or 1) == 0 then return _("Word Wise off") end
    if id == "definitions" then
        if (state.dictionary or "") == "" then return _("Choose a dictionary") end
        return (state.overlay_hints or 1) == 0 and _("Off") or _("On")
    end
    if id == "marks" then
        return (state.overlay_underline or 1) == 0 and _("Off") or _("On")
    end
    if id == "auto" then
        if (state.overlay_hints or 1) == 0 then return _("Definitions off") end
        if (state.dictionary or "") == "" then return _("Choose a dictionary") end
        if state.word_labels_available == false then return _("Word labels unavailable") end
        if (state.auto_hints or 1) == 0 then return _("Off") end
        return Navigation.option("auto_hint_min_band", state.auto_hint_min_band).label
    end
    return ""
end

local function wordwise_rows(state)
    local definitions = {
        {
            id = "show_hints", text = _("Show definitions"), checked = state.overlay_hints ~= 0,
            help_body = _("Show a short definition above or below words while you read."),
        },
        {
            id = "position", text = _("Definition position"),
            mandatory = state.hint_position == 2 and _("Below") or _("Above"),
            help_text = _("Automatic hints can switch sides when the chosen side has no room. Hints for words you looked up stay on the chosen side."),
        },
        {
            id = "hint_spacing", text = _("Hint spacing"),
            mandatory = Navigation.hint_spacing(state.hint_spacing).label,
            help_text = _("Set the gap between a hint and its word. Hints also need space from the neighboring line."),
        },
        {
            id = "hint_appearance", text = _("Hint appearance"), children = {
                { id = "hint_font", text = _("Font"), help_body = _("Choose the font used for hints.") },
                { id = "hint_font_size", text = _("Text size"), help_body = _("Choose the hint size. LexiRead falls back to a smaller size when the preferred one does not fit.") },
                { id = "hint_visual_style", text = _("Style"), help_body = _("Choose a caret pointing to the word or plain hint text.") },
            },
            help_body = _("Change the hint font, size, and caret style."),
        },
        {
            id = "book_line_spacing", text = _("Line spacing for this book"),
            mandatory = state.book_line_spacing and T(_("%1%"), state.book_line_spacing),
            help_text = _("Make room for hints by spreading out the text in this book. This is the same setting as KOReader’s Line Spacing."),
        },
    }
    local marks = {
        {
            id = "mark_words", text = _("Mark words I've looked up"), checked = state.overlay_underline ~= 0,
            help_body = _("Underline or highlight words after you look them up."),
        },
        {
            id = "mark_style", text = _("Mark style"),
            mandatory = styles[state.mark_style or 1] or styles[1],
            help_body = _("Choose how looked-up words are marked on the page."),
        },
    }
    local automatic = {
        {
            id = "auto_show", text = _("Show automatic hints"), checked = state.auto_hints ~= 0,
            help_text = _("Shows short glosses for words worth learning before you look them up. It never marks or schedules a word; tapping a hint counts as a lookup."),
        },
        {
            id = "auto_hint_min_band", text = _("Word difficulty"),
            mandatory = Navigation.option("auto_hint_min_band", state.auto_hint_min_band).label,
            help_text = _("Choose the easiest words eligible for automatic hints. Vocabulary profiles and word frequency are separate sources. Rare is not a CEFR label. A hint is shown only if a short definition fits."),
        },
        {
            id = "auto_hint_include_specialist", text = _("Specialist topics"),
            checked = (state.auto_hint_include_specialist or 1) == 1,
            help_text = _("Allow words labelled as specialist topics if they meet your difficulty setting."),
        },
        {
            id = "auto_line_density", text = _("Hints per line"),
            mandatory = Navigation.option("auto_line_density", state.auto_line_density).label,
            help_text = _("Choose how many automatic hints may appear on one line when there is room. Two hints per line is the default."),
        },
        {
            id = "auto_hint_selection", text = _("Word selection"),
            mandatory = Navigation.option("auto_hint_selection", state.auto_hint_selection).label,
            help_text = _("Choose a saved word-selection profile. Off disables only the profile and keeps the standard Word difficulty and specialist rules. Experimental profile uses the bundled experiment settings; Custom profile loads lexiread-hint-profile.json from KOReader's settings directory. A missing or broken profile falls back to the standard rules."),
        },
    }
    local rows = {
        { id = "show_wordwise", text = _("Show Word Wise"), checked = state.overlay_enabled ~= 0 },
        {
            id = "dictionary", text = _("Definition dictionary"),
            mandatory = state.dictionary ~= "" and state.dictionary or _("Choose"),
        },
        {
            id = "threshold", text = _("Minimum lookups"), mandatory = tostring(state.threshold or 3),
            help_text = _("Controls when repeated lookups add a word mark, hint, and review card."),
        },
        {
            id = "definitions", text = _("Definitions on page"),
            mandatory = Navigation.wordwise_group_state(state, "definitions"), children = definitions,
        },
        {
            id = "contextual_sense", text = _("Contextual sense"),
            mandatory = Navigation.option("contextual_sense", state.contextual_sense).label,
            help_text = _("Show the dictionary sense chosen from the sentence where you looked up a word. Off keeps word-level definitions only. A missing or uncertain sense falls back to the normal definition."),
        },
        {
            id = "marks", text = _("Word marks"),
            mandatory = Navigation.wordwise_group_state(state, "marks"), children = marks,
        },
        {
            id = "auto", text = _("Automatic hints"),
            mandatory = Navigation.wordwise_group_state(state, "auto"), children = automatic,
            help_text = _("Choose which words get a short hint. Hints use the bundled learning glossary; your definition dictionary still supplies looked-up words."),
        },
        {
            id = "resume", text = _("Start helping again after a lookup"),
            checked = state.reopen_known ~= 0,
        },
    }
    return rows
end

local function history_rows(state)
    local imported = state.history_imported == true
    local rows = {
        {
            id = "show_wordwise", text = _("Show Word Wise"), checked = state.overlay_enabled ~= 0,
            help_body = _("Turn all LexiRead on-page hints and word marks on or off."),
        },
        {
            id = "dictionary", text = _("Definition dictionary"),
            mandatory = state.dictionary ~= "" and state.dictionary or _("Choose"),
            help_body = _("Choose the source for short hints. Review follows this choice when no separate review dictionary is set."),
        },
        {
            id = "threshold", text = _("Minimum lookups"), mandatory = tostring(state.threshold or 3),
            help_text = _("Controls when repeated lookups add a word mark, hint, and review card."),
        },
        {
            id = "definitions", text = _("Definitions on page"),
            mandatory = Navigation.wordwise_group_state(state, "definitions"), children = definitions,
            help_body = _("Control whether and how definitions appear on the reading page."),
        },
        {
            id = "marks", text = _("Word marks"),
            mandatory = Navigation.wordwise_group_state(state, "marks"), children = marks,
            help_body = _("Control marks for words you have looked up."),
        },
        {
            id = "auto", text = _("Automatic hints"),
            mandatory = Navigation.wordwise_group_state(state, "auto"), children = automatic,
            help_text = _("Choose which words get a short hint. Hints use the bundled learning glossary; your definition dictionary still supplies looked-up words."),
        },
        {
            id = "resume", text = _("Start helping again after a lookup"),
            checked = state.reopen_known ~= 0,
            help_body = _("When a Known word is looked up again, make it a learning word and resume hints and review cards."),
        },
    }

    return rows
end

local function history_rows(state)
    local imported = state.history_imported == true
    return {
        {
            id = "import", text = imported and _("KOReader history imported") or _("Import KOReader history"),
            enabled = not imported,
            help_body = _("Import words you looked up in KOReader before using LexiRead. Imported words do not get review cards automatically."),
        },
        {
            id = "build", text = _("Build hints from earlier lookups"),
            help_body = _("Create short hints and review cards from lookups already saved in LexiRead."),
        },
    }
end

function Navigation.review_rows(state)
    local daily = {
        {
            id = "review_new_per_day", text = _("New words per day"),
            help_body = _("Maximum new words introduced each day. Choose Off to stop adding new words, or No limit to review every due word."),
        },
        {
            id = "review_day_start", text = _("New day starts at"),
            help_body = _("The hour when a new review day begins. Useful if you study after midnight."),
        },
        {
            id = "review_order", text = _("Review order"),
            help_body = _("Choose whether due words or new words appear first, or mix both by due date."),
        },
        {
            id = "review_session_size", text = _("Words per session"),
            help_body = _("Stop after this many words and show a session-complete message. All due removes the limit."),
        },
    }
    local answer = {
        {
            id = "review_dictionary", text = _("Answer dictionary"),
            help_body = _("Choose which dictionary supplies full review answers. Follow Word Wise uses the same dictionary as your reading hints."),
        },
        {
            id = "review_show_context", text = _("Reading context"),
            help_body = _("Show the saved sentence from the book with the answer."),
        },
        {
            id = "review_show_dictionary", text = _("Dictionary name"),
            help_body = _("Show which dictionary supplied the answer."),
        },
        {
            id = "review_show_hint", text = _("Hint above answer"),
            help_body = _("Show the short hint above the full answer when one is available."),
        },
        {
            id = "review_card_mode", text = _("Card style"),
            help_body = _("Show answer displays the full entry immediately. Recall first hides it until you tap Show answer."),
        },
    }
    local intervals = {
        {
            id = "review_target_retention", text = _("Target retention"),
            help_body = _("Higher retention means shorter intervals and more reviews. 90% is the default."),
        },
        {
            id = "review_max_interval", text = _("Maximum interval"),
            help_body = _("Cap how far ahead a review can be scheduled. Stability is not changed."),
        },
        {
            id = "review_again_minutes", text = _("Again delay"),
            help_body = _("How soon an Again card comes back during this session."),
        },
    }
    local session = {
        {
            id = "review_undo_depth", text = _("Undo steps"),
            help_body = _("How many grades you can undo in the current review session."),
        },
        {
            id = "review_show_intervals", text = _("Show next interval"),
            help_body = _("Show the next review delay on the Again, Hard, Good, and Easy buttons."),
        },
    }
    return {
        {
            id = "review_daily", text = _("Daily plan"), children = daily,
            help_body = _("Control how many words enter review and in which order."),
            mandatory = Navigation.option("review_new_per_day", state.review_new_per_day).label,
        },
        {
            id = "review_answer", text = _("Answer"), children = answer,
            help_body = _("Choose what the answer side shows."),
            mandatory = Navigation.option("review_card_mode", state.review_card_mode).label,
        },
        {
            id = "review_intervals", text = _("Intervals"), children = intervals,
            help_body = _("Tune scheduling without changing the FSRS memory model."),
            mandatory = Navigation.option("review_target_retention", state.review_target_retention).label,
        },
        {
            id = "review_session", text = _("Session"), children = session,
            help_body = _("Control undo and grade-button display."),
            mandatory = Navigation.option("review_undo_depth", state.review_undo_depth).label,
        },
    }
end

function Navigation.root(state)
    local due = state.due or 0
    local waiting = state.waiting or 0
    local words = state.words or 0
    return {
        {
            id = "review", text = _("Review"),
            mandatory = due > 0 and T(_("%1 due"), due) or (waiting > 0 and T(_("%1 waiting"), waiting) or nil),
            help_body = _("Review words that are due. Grade each answer to schedule the next review."),
        },
        {
            id = "review_settings", text = _("Review settings"),
            help_body = _("Customize daily limits, answer content, intervals, and undo."),
        },
        {
            id = "words", text = _("My words"),
            mandatory = words > 0 and tostring(words) or nil,
            help_body = _("Browse every saved word, its status, lookup count, and reading history."),
        },
        {
            id = "book", text = _("This book's lookups"),
            enabled = state.has_document == true,
            mandatory = not state.has_document and _("Open a book") or nil,
            help_body = _("See lookups from the current book, grouped by chapter and word."),
        },
        {
            id = "wordwise", text = _("Word Wise"), mandatory = Navigation.wordwise_state(state),
            children = wordwise_rows(state),
            help_body = _("Configure on-page hints, word marks, and automatic vocabulary help."),
        },
        {
            id = "history", text = _("History and data"), children = history_rows(state),
            help_body = _("Import KOReader history or build hints and cards from saved lookups."),
        },
        {
            id = "about", text = _("About and updates"),
            help_body = _("See the installed version, check for updates, and choose whether LexiRead checks once a day."),
        },
    }
end

return Navigation
