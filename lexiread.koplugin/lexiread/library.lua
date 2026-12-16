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

local Help = require("lexiread/help")
local Jump = require("lexiread/jump")
local Context = require("lexiread/context")
local ListChrome = require("lexiread/listchrome")
local ListHeader = require("lexiread/listheader")
local LookupList = require("lexiread/lookuplist")
local Navigation = require("lexiread/navigation")
local RichText = require("lexiread/richtext")
local Words = require("lexiread/words")

local Library = {}
local MENU_ROWS = 15
local PAGE_SIZE = MENU_ROWS - 2 -- reserve a row for each data page control

local function backItem(plugin, menu)
    return {
        text = _("Back to LexiRead"),
        callback = function()
            if menu then UIManager:close(menu) end
            if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end,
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

local function shorten(text, limit)
    text = Words.clean(text or "")
    if #text <= limit then return text end
    local prefix = util.fixUtf8(text:sub(1, math.max(1, limit - 1)), "")
    local word_boundary = prefix:match("^(.*%s)%S*$")
    if word_boundary and #word_boundary >= limit * 0.6 then prefix = word_boundary end
    return prefix:gsub("%s+$", "") .. "…"
end

local function bookTitle(event)
    return event.book_title and event.book_title ~= "" and event.book_title or _("Unknown book")
end

local function contextualSenseEnabled(plugin)
    return plugin.setting and Navigation.contextual_sense_enabled(plugin:setting("contextual_sense", 1))
end

local function contextualSenseForEvent(plugin, event)
    if not contextualSenseEnabled(plugin) or not event or not event.id then return nil end
    local db = plugin:database()
    if not db or not db.lookupSense then return nil end
    local preferred = plugin.hintDictionary and plugin:hintDictionary() or nil
    local sense = db:lookupSense(event.id, preferred)
    if type(sense) == "string" and sense ~= "" then return sense end
end

local function holdItem(_, item)
    return Help.onMenuHold(item)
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
        local title = bookTitle(event)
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

local function showLookupContext(plugin, event, cancel_label, show_actions, close)
    local sections = {}
    if event.author and event.author ~= "" then
        sections[#sections + 1] = RichText.meta(event.author)
    end
    if event.chapter and event.chapter ~= "" then
        sections[#sections + 1] = RichText.meta(event.chapter)
    end
    if event.looked_up_at then
        sections[#sections + 1] = RichText.meta(Context.dateTime(event.looked_up_at))
    end
    if event.source == "history" then
        sections[#sections + 1] = RichText.meta(_("Imported history"))
    end
    local contextual_sense = contextualSenseForEvent(plugin, event)
    if contextual_sense then
        sections[#sections + 1] = RichText.heading(_("Sense in this lookup"))
        sections[#sections + 1] = "<p>" .. RichText.paragraph(contextual_sense) .. "</p>"
    end
    sections[#sections + 1] = RichText.heading(_("Reading context"))
    if event.excerpt and event.excerpt ~= "" then
        sections[#sections + 1] = RichText.context(Context.markFragment(event.excerpt))
    else
        sections[#sections + 1] = "<p>" .. RichText.paragraph(_("No reading context saved")) .. "</p>"
    end

    local dialog
    local buttons = {}
    if show_actions then
        local can_open, reason = Jump.canOpen(plugin, event)
        if can_open then
            buttons[#buttons + 1] = {
                text = _("Open passage"),
                callback = function()
                    plugin:run(function()
                        Jump.to(plugin, event, function()
                            UIManager:close(dialog)
                            if close then close() end
                        end)
                    end, true)
                end,
            }
        else
            sections[#sections + 1] = RichText.meta(reason)
        end
    end
    buttons[#buttons + 1] = {
        text = cancel_label,
        font_bold = false,
        callback = function() UIManager:close(dialog) end,
    }
    dialog = TextViewer:new{
        title = bookTitle(event),
        title_shrink_font_to_fit = true,
        text = RichText.document(table.concat(sections)),
        text_format = "html",
        show_menu = false,
        height = math.min(math.floor(Screen:getHeight() * 0.82), Screen:scaleBySize(460)),
        buttons_table = { buttons },
    }
    UIManager:show(dialog)
end

function Library.showLookupEvent(plugin, event, close)
    showLookupContext(plugin, event, _("Cancel"), true, close)
end

function Library.showLookupContext(plugin, event)
    showLookupContext(plugin, event, _("Back"), false)
end

function Library.showTimeline(plugin, word, _offset, close_parent)
    local timeline = LookupList:new{
        title = T(_("Lookups for %1"), word.label),
        word = word.label,
        total = word.lookup_count,
        fetch = function(offset, limit)
            return plugin:database():timeline(word.key, limit, offset)
        end,
        headline = bookTitle,
        activate = function(event, list)
            plugin:run(function()
                Library.showLookupEvent(plugin, event, function()
                    list:onClose()
                    if close_parent then close_parent() end
                end)
            end, true)
        end,
        preview = function(event)
            plugin:run(function() Library.showLookupContext(plugin, event) end, true)
        end,
    }
    UIManager:show(timeline)
end

function Library.showProfile(plugin, key, on_change, options)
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
            Library.showProfile(plugin, key, on_change, options)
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
    local buttons = { {
        {
            text = _("Lookup history"),
            callback = function()
                plugin:run(function()
                    Library.showTimeline(plugin, word, 0, function()
                        UIManager:close(dialog)
                        if options and options.close_parent then options.close_parent() end
                    end)
                end, true)
            end,
        },
    } }
    buttons[#buttons + 1] = {
        {
            text = word.status == "known" and _("Start helping again") or _("Mark as known"),
            callback = function() requestStatus(word.status == "known" and "tracked" or "known") end,
        },
        {
            text = word.status == "ignored" and _("Show this word again") or _("Hide this word"),
            font_bold = false,
            callback = function() requestStatus(word.status == "ignored" and "tracked" or "ignored") end,
        },
    }
    buttons[#buttons + 1] = {
        { text = options and options.back_text or _("Back to LexiRead"), font_bold = false, callback = function()
            UIManager:close(dialog)
            if not options and plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end },
    }
    local hint_source = plugin:hintDictionary()
    local definition = db:bestDefinition(key, hint_source)
    local contextual_sense
    if contextualSenseEnabled(plugin) and db.latestLookupSense then
        contextual_sense = db:latestLookupSense(key, hint_source)
    end
    local saved_excerpt, excerpt_time = db:latestExcerpt(key)
    local excerpt = Context.markFragment(Context.sentence(saved_excerpt, word.label))
    local threshold = db:getSetting("lookup_threshold") or 3
    local remaining = math.max(0, threshold - word.lookup_count)
    local books = db:bookCount(key)
    local hint_note
    if word.status == "tracked" then
        if db:getSetting("overlay_enabled") == 0 or db:getSetting("overlay_hints") == 0 then
            hint_note = _("Inline hints are off.")
        elseif not hint_source then
            hint_note = _("Choose a definition dictionary in Word Wise.")
        elseif remaining > 0 then
            hint_note = T(N_("%1 more lookup to reach your hint threshold.",
                "%1 more lookups to reach your hint threshold.", remaining), remaining)
            if plugin.autoHintFor and plugin:autoHintFor(key) then
                hint_note = _("Automatic hint is on. ") .. hint_note
            end
        elseif not plugin:hintFor(key) then
            hint_note = _("No short hint in the selected Word Wise dictionary.")
        end
    end
    local counts = T(_("%1 · %2"),
        T(N_("%1 lookup", "%1 lookups", word.lookup_count), word.lookup_count),
        T(N_("%1 book", "%1 books", books), books))
    local status = RichText.escape(Navigation.status_label(word.status))
    local sections = {
        '<p style="' .. RichText.META_STYLE .. '; margin: 0 0 1em"><strong>' .. status
            .. "</strong> · " .. RichText.escape(counts) .. "</p>",
        RichText.heading(_("Definition")),
        "<p>" .. RichText.paragraph(definition and shorten(definition, 240)
            or _("No definition saved yet")) .. "</p>",
    }
    if type(contextual_sense) == "string" and contextual_sense ~= "" then
        sections[#sections + 1] = RichText.heading(_("Sense in latest lookup"))
        sections[#sections + 1] = "<p>" .. RichText.paragraph(contextual_sense) .. "</p>"
    end
    if hint_note then
        sections[#sections + 1] = '<p style="' .. RichText.META_STYLE .. '; margin: 0 0 0.8em"><strong>'
            .. RichText.escape(_("Word Wise")) .. "</strong> · "
            .. RichText.escape(hint_note) .. "</p>"
    end
    if excerpt ~= "" then
        sections[#sections + 1] = RichText.heading(_("Reading context"))
        if excerpt_time then
            sections[#sections + 1] = RichText.meta(Context.dateTime(excerpt_time))
        end
        sections[#sections + 1] = RichText.context(excerpt)
    end
    dialog = TextViewer:new{
        title = word.label,
        title_shrink_font_to_fit = true,
        text = RichText.document(table.concat(sections)),
        text_format = "html",
        show_menu = false,
        height = math.min(math.floor(Screen:getHeight() * 0.82), Screen:scaleBySize(460)),
        buttons_table = buttons,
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
    local empty = db:wordCount() == 0
    local state = { search = "", filter = filters[1], sort = sorts[1], offset = 0 }
    local menu
    local function closeMenu() UIManager:close(menu) end
    local function refresh()
        local results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        if #results == 0 and state.offset > 0 then
            state.offset = math.max(0, state.offset - PAGE_SIZE)
            results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        end
        local items = {}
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
            items[#items + 1] = { text = _("Previous words"), callback = function() goTo(math.max(0, state.offset - PAGE_SIZE)) end }
        end
        for index = 1, math.min(#results, PAGE_SIZE) do
            local row = results[index]
            local display = Navigation.library_row(row)
            items[#items + 1] = {
                text = display.text,
                mandatory = display.mandatory,
                bold = true,
                help_title = display.text,
                help_body = _("Tap to open this word's profile and review history. Long-press for this help."),
                hold_label = _("Open history"),
                callback = function()
                    plugin:run(function()
                        Library.showProfile(plugin, row.key, refresh, {
                            back_text = _("Back"), close_parent = closeMenu,
                        })
                    end, true)
                end,
                hold_callback = function()
                    plugin:run(function() Library.showTimeline(plugin, row, 0, closeMenu) end, true)
                end,
            }
        end
        if #results > PAGE_SIZE then
            items[#items + 1] = { text = _("More words"), callback = function() goTo(state.offset + PAGE_SIZE) end }
        end
        menu:switchItemTable(_("My words"), items, nil, nil, viewSubtitle(state))
        if menu.title_bar then menu.title_bar:setSubTitle(viewSubtitle(state), true) end
    end
    local function setOption(key, value)
        plugin:run(function()
            state[key], state.offset = value, 0
            refresh()
        end, true)
    end
    local width = Screen:getWidth()
    menu = Menu:new{
        title = _("My words"), width = width, height = Screen:getHeight(),
        is_popout = false, is_borderless = true, single_line = true, is_enable_shortcut = false,
        items_per_page = MENU_ROWS,
        onMenuHold = holdItem,
        onLeftButtonTap = function() backItem(plugin, menu).callback() end,
        custom_title_bar = ListHeader:new{
            title_options = {
                width = width, fullscreen = true, title = _("My words"), with_bottom_line = true,
                subtitle = not empty and viewSubtitle(state) or nil,
                left_icon = "chevron.left", left_icon_tap_callback = function() backItem(plugin, menu).callback() end,
                close_callback = function() menu:onClose() end,
            },
            actions = not empty and {
                { text = _("Search"), callback = function()
                    showSearch(state.search, function(value) setOption("search", value) end)
                end },
                { text = _("Filter"), font_bold = false, callback = function()
                    showChoices(_("Filter words"), filters, function(value) setOption("filter", value) end)
                end },
                { text = _("Sort"), font_bold = false, callback = function()
                    showChoices(_("Sort words"), sorts, function(value) setOption("sort", value) end)
                end },
            } or nil,
        },
    }
    if empty then
        menu:switchItemTable(_("My words"), {
            { text = _("No words yet"), bold = true, select_enabled = false },
            { text = _("Hold a word while reading to look it up."), dim = true, select_enabled = false },
        })
    else
        refresh()
    end
    ListChrome.hideSinglePagePager(menu)
    UIManager:show(menu)
end

return Library
