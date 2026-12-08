local ButtonDialog = require("ui/widget/buttondialog")
local InputDialog = require("ui/widget/inputdialog")
local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local _ = require("gettext")
local N_ = _.ngettext

local Navigation = require("lexiread/navigation")
local Words = require("lexiread/words")

local Library = {}
local PAGE_SIZE = 10
local TIMELINE_SIZE = 12

local filters = {
    { "", _("All") }, { "tracked", _("Learning") }, { "known", _("Known") }, { "ignored", _("Hidden") },
}
local sorts = {
    { "count", _("Most looked up") }, { "recent", _("Most recent") }, { "alphabet", _("Alphabetical") },
}

local function showChoices(title, choices, select_choice)
    local dialog
    local buttons = {}
    for _, choice in ipairs(choices) do
        buttons[#buttons + 1] = {{
            text = choice[2],
            callback = function()
                UIManager:close(dialog)
                select_choice(choice)
            end,
        }}
    end
    dialog = ButtonDialog:new{ title = title, buttons = buttons }
    UIManager:show(dialog)
end

local function dateLabel(timestamp)
    return os.date("%Y-%m-%d %H:%M", timestamp)
end

local function timeline_text(entries)
    local sections = {}
    local day, book, chapter
    for _, event in ipairs(entries) do
        local event_day = os.date("%Y-%m-%d", event.looked_up_at)
        if event_day ~= day then
            day, book, chapter = event_day, nil, nil
            sections[#sections + 1] = os.date("%a %d %b", event.looked_up_at)
        end
        local title = event.book_title ~= "" and event.book_title or _("Unknown book")
        if title ~= book then
            book, chapter = title, nil
            sections[#sections + 1] = "  " .. title
        end
        local event_chapter = event.chapter or ""
        if event_chapter ~= chapter then
            chapter = event_chapter
            if chapter ~= "" then sections[#sections + 1] = "    " .. chapter end
        end
        local parts = { os.date("%H:%M", event.looked_up_at) }
        if event.source == "history" then parts[#parts + 1] = _("Imported history") end
        local line = table.concat(parts, " · ")
        if event.excerpt ~= "" then line = line .. "\n" .. event.excerpt end
        sections[#sections + 1] = line
    end
    return table.concat(sections, "\n\n")
end

function Library.timeline_text(entries)
    return timeline_text(entries)
end

function Library.showTimeline(plugin, word, offset)
    local db = plugin:database()
    local entries = db:timeline(word.key, TIMELINE_SIZE, offset)
    local text = timeline_text(entries)
    if text == "" then text = _("No lookups recorded.") end

    local viewer
    local function turn(new_offset)
        plugin:run(function()
            UIManager:close(viewer)
            Library.showTimeline(plugin, word, new_offset)
        end, true)
    end

    viewer = TextViewer:new{
        title = T(_("Lookups for %1 (%2–%3 of %4)"), word.label, offset + 1, offset + #entries, word.lookup_count),
        text = text,
        buttons_table = {{
            {
                text = _("Newer lookups"),
                enabled = offset > 0,
                callback = function() turn(offset - TIMELINE_SIZE) end,
            },
            {
                text = _("Earlier lookups"),
                enabled = offset + #entries < word.lookup_count,
                callback = function() turn(offset + TIMELINE_SIZE) end,
            },
            { text = _("Close"), callback = function() UIManager:close(viewer) end },
        }},
    }
    UIManager:show(viewer)
end

function Library.showProfile(plugin, key, on_change)
    local db = plugin:database()
    local word = db:getWord(key)
    if not word then return end
    local dialog
    local function changeStatus(status)
        plugin:run(function()
            db:setStatus(key, status)
            plugin.popup_key = nil
            plugin:updateMark(key, true)
            -- A word that crossed the threshold while it was known missed the
            -- automatic card. Re-check whenever its status changes.
            plugin:createCards(key)
            UIManager:close(dialog)
            if on_change then on_change() end
            Library.showProfile(plugin, key, on_change)
        end, true)
    end
    local function requestStatus(status)
        if status == "ignored" and word.status ~= "ignored" then
            local ConfirmBox = require("ui/widget/confirmbox")
            UIManager:show(ConfirmBox:new{
                text = _("Hide this word? LexiRead will stop showing hints and review cards for it."),
                ok_text = _("Hide"),
                ok_callback = function() changeStatus("ignored") end,
            })
        else
            changeStatus(status)
        end
    end
    local buttons = {
        {
            {
                text = _("Lookup history"),
                callback = function()
                    plugin:run(function() Library.showTimeline(plugin, word, 0) end, true)
                end,
            },
        },
        {
            {
                text = word.status == "known" and _("Start helping again") or _("Mark as known"),
                callback = function() requestStatus(word.status == "known" and "tracked" or "known") end,
            },
        },
        {
            {
                text = word.status == "ignored" and _("Show this word again") or _("Hide this word"),
                callback = function() requestStatus(word.status == "ignored" and "tracked" or "ignored") end,
            },
            { text = _("Close"), callback = function() UIManager:close(dialog) end },
        },
    }
    local hint_source = plugin:hintDictionary()
    local hint = hint_source and db:wordHint(key, hint_source)
    local books = db:bookCount(key)
    local lines = {
        word.label,
        T(_("%1 · %2"),
            T(N_("%1 lookup", "%1 lookups", word.lookup_count), word.lookup_count),
            T(N_("%1 book", "%1 books", books), books)),
        T(_("Status: %1"), Navigation.status_label(word.status)),
    }
    if hint then
        lines[#lines + 1] = T(_("Hint from %1"), hint_source)
    elseif hint_source then
        lines[#lines + 1] = _("No hint saved yet")
    else
        lines[#lines + 1] = _("No hint dictionary selected")
    end
    lines[#lines + 1] = T(_("Last looked up: %1"), dateLabel(word.last_lookup))
    if word.first_lookup ~= word.last_lookup then
        lines[#lines + 1] = T(_("First looked up: %1"), dateLabel(word.first_lookup))
    end
    dialog = ButtonDialog:new{
        title = table.concat(lines, "\n"),
        buttons = buttons,
    }
    UIManager:show(dialog)
end

local function showSearch(search, on_change)
    local input
    input = InputDialog:new{
        title = _("Search my words"),
        input = search,
        buttons = {{
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(input) end },
            {
                text = _("Search"), id = "search",
                is_enter_default = true,
                callback = function()
                    local text = Words.clean(input:getInputText())
                    UIManager:close(input)
                    on_change(text)
                end,
            },
        }},
    }
    UIManager:show(input)
    input:onShowKeyboard()
end

function Library.show(plugin)
    local db = plugin:database()
    local menu = Menu:new{
        title = _("My words"), width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true, single_line = true,
        items_per_page = PAGE_SIZE + 5,
    }
    if db:wordCount() == 0 then
        menu.is_enable_shortcut = false
        menu:switchItemTable(_("My words"), {
            { text = _("No words yet"), bold = true, select_enabled = false },
            { text = _("Look up a word while reading. It will appear here."), dim = true, select_enabled = false },
        })
        UIManager:show(menu)
        return
    end

    local state = { search = "", filter = filters[1], sort = sorts[1], offset = 0 }
    local function refresh()
        local results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        if #results == 0 and state.offset > 0 then
            state.offset = state.offset - PAGE_SIZE
            results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        end
        local items = {
            { text = _("Search"), mandatory = state.search ~= "" and state.search or nil },
            { text = _("Show"), mandatory = state.filter[2] },
            { text = _("Sort"), mandatory = state.sort[2] },
        }
        local function setOption(key, value)
            plugin:run(function()
                state[key], state.offset = value, 0
                refresh()
            end, true)
        end
        items[1].callback = function() showSearch(state.search, function(value) setOption("search", value) end) end
        items[2].callback = function() showChoices(_("Show words"), filters, function(value) setOption("filter", value) end) end
        items[3].callback = function() showChoices(_("Sort words"), sorts, function(value) setOption("sort", value) end) end

        local function goTo(offset)
            plugin:run(function()
                state.offset = offset
                refresh()
            end, true)
        end
        local function clear()
            plugin:run(function()
                state.search, state.filter, state.sort, state.offset = "", filters[1], sorts[1], 0
                refresh()
            end, true)
        end
        if #results == 0 then
            items[#items + 1] = { text = _("No words match this view."), dim = true, select_enabled = false }
            items[#items + 1] = { text = _("Clear search and filters"), callback = clear }
        end
        if state.offset > 0 then
            items[#items + 1] = { text = _("Previous words"), callback = function() goTo(state.offset - PAGE_SIZE) end }
        end
        for index = 1, math.min(#results, PAGE_SIZE) do
            local row = results[index]
            local display = Navigation.library_row(row)
            items[#items + 1] = {
                text = display.text,
                mandatory = display.mandatory,
                callback = function()
                    plugin:run(function() Library.showProfile(plugin, row.key, refresh) end, true)
                end,
            }
        end
        if #results > PAGE_SIZE then
            items[#items + 1] = { text = _("More words"), callback = function() goTo(state.offset + PAGE_SIZE) end }
        end
        menu:switchItemTable(_("My words"), items)
    end
    refresh()
    UIManager:show(menu)
end

return Library
