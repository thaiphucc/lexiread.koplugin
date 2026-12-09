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
    auto_hint_density = {
        { label = _("Rare academic words") },
        { label = _("Balanced") },
        { label = _("Broader support") },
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
        or id == "definitions" or id == "marks" or id == "auto" then return true end
    if (state.overlay_enabled or 1) == 0 then return false end
    local dictionary = state.dictionary or ""
    if id == "show_hints" then return dictionary ~= "" end
    if id == "position" or id == "hint_spacing" or id == "hint_appearance" or Navigation.OPTIONS[id] then
        if id == "auto_hint_density" and state.metadata_available == false then return false end
        return dictionary ~= "" and (state.overlay_hints or 1) ~= 0
    end
    if id == "mark_style" then return (state.overlay_underline or 1) ~= 0 end
    if id:match("^auto_") then
        return dictionary ~= "" and (state.overlay_hints or 1) ~= 0
            and state.metadata_available ~= false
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
        if state.metadata_available == false then return _("Metadata missing") end
        if (state.auto_hints or 1) == 0 then return _("Off") end
        return Navigation.option("auto_hint_density", state.auto_density).label
    end
    return ""
end

local function wordwise_rows(state)
    local definitions = {
        { id = "show_hints", text = _("Show definitions"), checked = state.overlay_hints ~= 0 },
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
                { id = "hint_font", text = _("Font") },
                { id = "hint_font_size", text = _("Text size") },
                { id = "hint_visual_style", text = _("Style") },
            },
        },
        {
            id = "book_line_spacing", text = _("Line spacing for this book"),
            mandatory = state.book_line_spacing and T(_("%1%"), state.book_line_spacing),
            help_text = _("Make room for hints by spreading out the text in this book. This is the same setting as KOReader’s Line Spacing."),
        },
    }
    local marks = {
        { id = "mark_words", text = _("Mark words I've looked up"), checked = state.overlay_underline ~= 0 },
        {
            id = "mark_style", text = _("Mark style"),
            mandatory = styles[state.mark_style or 1] or styles[1],
        },
    }
    local automatic = {
        {
            id = "auto_show", text = _("Show automatic hints"), checked = state.auto_hints ~= 0,
            help_text = _("Shows short glosses for words worth learning before you look them up. It never marks or schedules a word; tapping a hint counts as a lookup."),
        },
        {
            id = "auto_hint_density", text = _("Word difficulty"),
            mandatory = Navigation.option("auto_hint_density", state.auto_density).label,
            help_text = _("Choose the range of words that qualify for automatic hints using Longman frequency and communication labels."),
        },
        {
            id = "auto_technical", text = _("Technical terms"), checked = state.auto_technical == 1,
            help_text = _("Include words whose senses are all labelled technical. Off by default."),
        },
        {
            id = "auto_subject", text = _("Subject-specific terms"), checked = state.auto_subject == 1,
            help_text = _("Include words whose senses are all labelled for a subject such as law, medicine, or biology. Off by default."),
        },
        {
            id = "auto_awl", text = _("Prioritize Academic Word List"), checked = state.auto_awl ~= 0,
            help_text = _("Gives academic words priority within your difficulty setting."),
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
    return {
        {
            id = "import", text = imported and _("KOReader history imported") or _("Import KOReader history"),
            enabled = not imported,
        },
        { id = "build", text = _("Build hints from earlier lookups") },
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
        },
        {
            id = "words", text = _("My words"),
            mandatory = words > 0 and tostring(words) or nil,
        },
        {
            id = "book", text = _("This book's lookups"),
            enabled = state.has_document == true,
            mandatory = not state.has_document and _("Open a book") or nil,
        },
        {
            id = "wordwise", text = _("Word Wise"), mandatory = Navigation.wordwise_state(state),
            children = wordwise_rows(state),
        },
        { id = "history", text = _("History and data"), children = history_rows(state) },
        { id = "about", text = _("About and updates") },
    }
end

return Navigation
