local ButtonDialog = require("ui/widget/buttondialog")
local InputDialog = require("ui/widget/inputdialog")
local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local _ = require("gettext")

local Words = require("lexiread/words")

local Library = {}
local PAGE_SIZE = 28
local TIMELINE_SIZE = 12

local status_labels = {
    tracked = _("Tracked"), known = _("Known"), ignored = _("Ignored"),
}
local filters = {
    { "", _("All") }, { "tracked", _("Tracked") }, { "known", _("Known") }, { "ignored", _("Ignored") },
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

local function formatEvent(event)
    local parts = { dateLabel(event.looked_up_at) }
    if event.book_title ~= "" then parts[#parts + 1] = event.book_title end
    if event.author ~= "" then parts[#parts + 1] = event.author end
    if event.chapter ~= "" then parts[#parts + 1] = event.chapter end
    if event.source == "history" then parts[#parts + 1] = _("Imported history") end
    local heading = table.concat(parts, " · ")
    if event.excerpt ~= "" then return heading .. "\n" .. event.excerpt end
    return heading
end

function Library.showTimeline(plugin, word, offset)
    local db = plugin:database()
    local entries = db:timeline(word.key, TIMELINE_SIZE, offset)
    local sections = {}
    for _, event in ipairs(entries) do sections[#sections + 1] = formatEvent(event) end

    local viewer
    local function turn(new_offset)
        plugin:run(function()
            UIManager:close(viewer)
            Library.showTimeline(plugin, word, new_offset)
        end, true)
    end

    viewer = TextViewer:new{
        title = T(_("Lookups for %1 (%2–%3 of %4)"), word.label, offset + 1, offset + #entries, word.lookup_count),
        text = table.concat(sections, "\n\n"),
        buttons_table = {{
            {
                text = _("Newer"),
                enabled = offset > 0,
                callback = function() turn(offset - TIMELINE_SIZE) end,
            },
            {
                text = _("Older"),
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
    local buttons = {{
        {
            text = _("Lookup history"),
            callback = function()
                plugin:run(function() Library.showTimeline(plugin, word, 0) end, true)
            end,
        },
    }, {
        {
            text = word.status == "known" and _("Resume reading help") or _("Mark known"),
            callback = function() changeStatus(word.status == "known" and "tracked" or "known") end,
        },
        {
            text = word.status == "ignored" and _("Stop ignoring") or _("Ignore word"),
            callback = function() changeStatus(word.status == "ignored" and "tracked" or "ignored") end,
        },
        { text = _("Close"), callback = function() UIManager:close(dialog) end },
    }}
    dialog = ButtonDialog:new{
        title = table.concat({
            word.label,
            T(_("Lookups: %1  ·  Books: %2"), word.lookup_count, db:bookCount(key)),
            T(_("Status: %1"), status_labels[word.status]),
            T(_("First lookup: %1"), dateLabel(word.first_lookup)),
            T(_("Latest lookup: %1"), dateLabel(word.last_lookup)),
        }, "\n"),
        buttons = buttons,
    }
    UIManager:show(dialog)
end

local function showSearch(search, on_change)
    local input
    input = InputDialog:new{
        title = _("Search vocabulary"),
        input = search,
        buttons = {{
            { text = _("Cancel"), callback = function() UIManager:close(input) end },
            {
                text = _("Search"),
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
    local state = { search = "", filter = filters[1], sort = sorts[1], offset = 0 }
    local menu = Menu:new{
        title = _("Vocabulary library"), width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true, single_line = true,
    }
    local function refresh()
        local results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        if #results == 0 and state.offset > 0 then
            state.offset = state.offset - PAGE_SIZE
            results = db:list(Words.key(state.search), state.filter[1], state.sort[1], PAGE_SIZE + 1, state.offset)
        end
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
        items[2].callback = function() showChoices(_("Filter vocabulary"), filters, function(value) setOption("filter", value) end) end
        items[3].callback = function() showChoices(_("Sort vocabulary"), sorts, function(value) setOption("sort", value) end) end

        local function goTo(offset)
            plugin:run(function()
                state.offset = offset
                refresh()
            end, true)
        end
        if #results == 0 then items[#items + 1] = { text = _("No matching words"), dim = true } end
        if state.offset > 0 then
            items[#items + 1] = { text = _("Previous results"), callback = function() goTo(state.offset - PAGE_SIZE) end }
        end
        for index = 1, math.min(#results, PAGE_SIZE) do
            local row = results[index]
            items[#items + 1] = {
                text = row.label,
                mandatory = tostring(row.lookup_count),
                callback = function()
                    plugin:run(function() Library.showProfile(plugin, row.key, refresh) end, true)
                end,
            }
        end
        if #results > PAGE_SIZE then
            items[#items + 1] = { text = _("More results"), callback = function() goTo(state.offset + PAGE_SIZE) end }
        end
        menu:switchItemTable(_("Vocabulary library"), items)
    end
    refresh()
    UIManager:show(menu)
end

return Library
