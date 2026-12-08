local T = require("ffi/util").template
local _ = require("gettext")

local Navigation = {}
local styles = { _("Underline"), _("Dotted underline"), _("Gray highlight") }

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
    return {
        text = row.label,
        mandatory = T(_("%1 · %2"), row.lookup_count, Navigation.status_label(row.status)),
    }
end

function Navigation.wordwise_state(state)
    if not state.dictionary or state.dictionary == "" then return _("Set up") end
    if state.overlay_enabled == 0 then return _("Off") end
    return _("On")
end

local function wordwise_rows(state)
    return {
        { id = "show_wordwise", text = _("Show Word Wise"), checked = state.overlay_enabled ~= 0 },
        {
            id = "dictionary", text = _("Hint dictionary"),
            mandatory = state.dictionary ~= "" and state.dictionary or _("Choose"),
        },
        { id = "show_hints", text = _("Show hints"), checked = state.overlay_hints ~= 0 },
        {
            id = "position", text = _("Hint position"),
            mandatory = state.hint_position == 2 and _("Below") or _("Above"),
        },
        { id = "threshold", text = _("Minimum lookups"), mandatory = tostring(state.threshold or 3) },
        { id = "mark_words", text = _("Mark words I've looked up"), checked = state.overlay_underline ~= 0 },
        {
            id = "mark_style", text = _("Mark style"),
            mandatory = styles[state.mark_style or 1] or styles[1],
        },
        {
            id = "resume", text = _("Start helping again after a lookup"),
            checked = state.reopen_known ~= 0,
        },
    }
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
    local words = state.words or 0
    return {
        {
            id = "review", text = _("Review"),
            mandatory = due > 0 and T(_("%1 due"), due) or nil,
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
    }
end

return Navigation
