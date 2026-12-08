local ButtonDialog = require("ui/widget/buttondialog")
local InputDialog = require("ui/widget/inputdialog")
local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local util = require("util")
local _ = require("gettext")
local N_ = _.ngettext

local Jump = require("lexiread/jump")
local Navigation = require("lexiread/navigation")
local Words = require("lexiread/words")

local Library = {}
local PAGE_SIZE = 10
local TIMELINE_SIZE = 12
-- Native Menu shows 15 rows. Three controls plus Back/Close are always
-- present; Previous/More consume one slot only when they appear.
local MENU_ROWS = 15

local function backItem(plugin, menu)
    return {
        text = _("Back to LexiRead"),
        callback = function()
            if menu then UIManager:close(menu) end
            if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end,
    }
end

local function closeItem(menu)
    return {
        text = _("Close"),
        callback = function() UIManager:close(menu) end,
    }
end

local function viewSubtitle(state)
    local parts = {}
    if state.filter[1] ~= "" then parts[#parts + 1] = state.filter[2] end
    if state.search ~= "" then parts[#parts + 1] = T(_("Search: %1"), state.search) end
    parts[#parts + 1] = state.sort[2]
    return table.concat(parts, " · ")
end

local filters = {
    { "", _("All") }, { "tracked", _("Learning") }, { "known", _("Known") }, { "ignored", _("Hidden") },
}
local sorts = {
    { "count", _("Most looked up") }, { "recent", _("Most recent") }, { "alphabet", _("Alphabetical") },
}

local function showChoices(title, choices, select_choice)
    local dialog
    local buttons = {}
    for choice_index, choice in ipairs(choices) do
        buttons[#buttons + 1] = {{
            text = choice[2],
            callback = function()
                UIManager:close(dialog)
                select_choice(choice)
            end,
        }}
    end
    buttons[#buttons + 1] = {{
        text = _("Back"),
        callback = function() UIManager:close(dialog) end,
    }}
    dialog = ButtonDialog:new{ title = title, buttons = buttons }
    UIManager:show(dialog)
end

local function dateLabel(timestamp)
    return os.date("%Y-%m-%d %H:%M", timestamp)
end

local function shorten(text, limit)
    text = Words.clean(text or "")
    if #text <= limit then return text end
    return util.fixUtf8(text:sub(1, math.max(1, limit - 3)) .. "...", "")
end

local function timeline_text(entries)
    local sections = {}
    local day, book, chapter
    for event_index, event in ipairs(entries) do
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

function Library.showTimeline(plugin, word, offset, close_parent)
    local db = plugin:database()
    local entries = db:timeline(word.key, TIMELINE_SIZE, offset)
    local menu = Menu:new{
        title = T(_("Lookups for %1"), word.label), width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true, single_line = true, is_enable_shortcut = false,
        items_per_page = TIMELINE_SIZE,
    }
    local items = {}
    items[#items + 1] = {
        text = _("Back to word"),
        callback = function()
            -- The profile remains underneath the timeline.
            UIManager:close(menu)
        end,
    }
    if #entries == 0 then
        items[#items + 1] = { text = _("No lookups recorded."), dim = true, select_enabled = false }
    end
    local day, book, chapter
    for event_index, event in ipairs(entries) do
        local event_day = os.date("%Y-%m-%d", event.looked_up_at)
        if event_day ~= day then
            day, book, chapter = event_day, nil, nil
            items[#items + 1] = { text = os.date("%a %d %b", event.looked_up_at), bold = true, select_enabled = false }
        end
        local title = event.book_title ~= "" and event.book_title or _("Unknown book")
        if title ~= book then
            book, chapter = title, nil
            items[#items + 1] = { text = title, select_enabled = false }
        end
        local event_chapter = event.chapter or ""
        if event_chapter ~= chapter then
            chapter = event_chapter
            if chapter ~= "" then items[#items + 1] = { text = chapter, select_enabled = false } end
        end
        local can_jump = type(event.book_path) == "string" and event.book_path ~= ""
            and type(event.locator) == "string" and event.locator ~= ""
        local entry = {
            text = event.excerpt ~= "" and shorten(event.excerpt, 90) or _("No reading context saved"),
            mandatory = can_jump and os.date("%H:%M", event.looked_up_at) or _("No position"),
            select_enabled = can_jump,
        }
        if can_jump then
            entry.callback = function()
                plugin:run(function()
                    Jump.to(plugin, event, function()
                        UIManager:close(menu)
                        if close_parent then close_parent() end
                    end)
                end, true)
            end
        end
        items[#items + 1] = entry
    end
    if offset > 0 then
        items[#items + 1] = {
            text = _("Newer lookups"),
            callback = function()
                UIManager:close(menu)
                Library.showTimeline(plugin, word, offset - TIMELINE_SIZE, close_parent)
            end,
        }
    end
    if offset + #entries < word.lookup_count then
        items[#items + 1] = {
            text = _("Earlier lookups"),
            callback = function()
                UIManager:close(menu)
                Library.showTimeline(plugin, word, offset + TIMELINE_SIZE, close_parent)
            end,
        }
    end
    menu:switchItemTable(T(_("Lookups for %1"), word.label), items)
    UIManager:show(menu)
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
    local buttons = {}
    if plugin.document then
        buttons[#buttons + 1] = {
            {
                text = _("Lookup history"),
                callback = function()
                    plugin:run(function()
                        Library.showTimeline(plugin, word, 0, function() UIManager:close(dialog) end)
                    end, true)
                end,
            },
        }
    else
        buttons[#buttons + 1] = {
            {
                text = _("Lookup history · open a book"),
                callback = function()
                    plugin:notify(_("Open a book to browse lookup history and jump back to a reading position."), 4)
                end,
            },
        }
    end
    buttons[#buttons + 1] = {
        {
            text = word.status == "known" and _("Start helping again") or _("Mark as known"),
            callback = function() requestStatus(word.status == "known" and "tracked" or "known") end,
        },
    }
    buttons[#buttons + 1] = {
        {
            text = word.status == "ignored" and _("Show this word again") or _("Hide this word"),
            callback = function() requestStatus(word.status == "ignored" and "tracked" or "ignored") end,
        },
    }
    buttons[#buttons + 1] = {
        { text = _("Back to LexiRead"), callback = function()
            UIManager:close(dialog)
            if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end },
    }
    buttons[#buttons + 1] = {
        { text = _("Close"), callback = function() UIManager:close(dialog) end },
    }
    local hint_source = plugin:hintDictionary()
    local definition, definition_source = db:bestDefinition(key, hint_source)
    local excerpt = shorten(db:latestExcerpt(key) or "", 180)
    local threshold = db:getSetting("lookup_threshold") or 3
    local remaining = math.max(0, threshold - word.lookup_count)
    local books = db:bookCount(key)
    local lines = {
        word.label,
        T(_("Status: %1 · %2 · %3"), Navigation.status_label(word.status),
            T(N_("%1 lookup", "%1 lookups", word.lookup_count), word.lookup_count),
            T(N_("%1 book", "%1 books", books), books)),
    }
    if definition then
        lines[#lines + 1] = T(_("Definition: %1"), shorten(definition, 240))
    else
        lines[#lines + 1] = _("No definition saved yet")
    end
    if excerpt ~= "" then
        lines[#lines + 1] = _("Reading context") .. "\n" .. excerpt
    end
    if word.status == "tracked" and hint_source and remaining > 0 then
        lines[#lines + 1] = T(N_("%1 more lookup until the definition.",
            "%1 more lookups until the definition.", remaining), remaining)
    end
    if definition_source then
        local source_label = definition_source == "lexiread-hints"
            and _("LexiRead glossary (built in)") or definition_source
        lines[#lines + 1] = definition_source == hint_source
            and T(_("Definition from %1"), source_label)
            or T(_("Saved definition from %1"), source_label)
    end
    if not hint_source then
        lines[#lines + 1] = _("Choose a definition dictionary under Word Wise to use it on the page.")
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
        items_per_page = MENU_ROWS,
    }
    if db:wordCount() == 0 then
        menu.is_enable_shortcut = false
        menu:switchItemTable(_("My words"), {
            { text = _("No words yet"), bold = true, select_enabled = false },
            { text = _("Look up a word while reading. It will appear here."), dim = true, select_enabled = false },
            backItem(plugin, menu),
            closeItem(menu),
        })
        UIManager:show(menu)
        return
    end

    local state = { search = "", filter = filters[1], sort = sorts[1], offset = 0 }
    local function page_size()
        local fixed = 3 + 2 -- controls + Back/Close
        if state.offset > 0 then fixed = fixed + 1 end
        -- Assume More exists while fetching; an exact fit is checked below.
        return math.max(1, MENU_ROWS - fixed - 1)
    end
    local function refresh()
        local size = page_size()
        local results = db:list(Words.key(state.search), state.filter[1], state.sort[1], size + 1, state.offset)
        if #results == 0 and state.offset > 0 then
            state.offset = math.max(0, state.offset - PAGE_SIZE)
            size = page_size()
            results = db:list(Words.key(state.search), state.filter[1], state.sort[1], size + 1, state.offset)
        end
        local has_more = #results > size
        local items = {
            { text = _("Search"), mandatory = state.search ~= "" and state.search or nil },
            { text = _("Filter"), mandatory = state.filter[2] },
            { text = _("Sort"), mandatory = state.sort[2] },
        }
        local function setOption(key, value)
            plugin:run(function()
                state[key], state.offset = value, 0
                refresh()
            end, true)
        end
        items[1].callback = function() showSearch(state.search, function(value) setOption("search", value) end) end
        items[2].callback = function() showChoices(_("Filter words"), filters, function(value) setOption("filter", value) end) end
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
            items[#items + 1] = { text = _("Previous words"), callback = function() goTo(math.max(0, state.offset - size)) end }
        end
        for index = 1, math.min(#results, size) do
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
        if has_more then
            items[#items + 1] = { text = _("More words"), callback = function() goTo(state.offset + size) end }
        end
        items[#items + 1] = backItem(plugin, menu)
        items[#items + 1] = closeItem(menu)
        menu:switchItemTable(_("My words"), items, nil, nil, viewSubtitle(state))
    end
    refresh()
    UIManager:show(menu)
end

return Library
