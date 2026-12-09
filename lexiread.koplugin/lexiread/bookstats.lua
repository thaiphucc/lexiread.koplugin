local Blitbuffer = require("ffi/blitbuffer")
local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local UIManager = require("ui/uimanager")
local _ = require("gettext")
local N_ = _.ngettext

local Library = require("lexiread/library")
local ListChrome = require("lexiread/listchrome")
local Words = require("lexiread/words")
local BookStats = {}
local DETAIL_PAGE_SIZE = 6

local function addHeading(items, label)
    items[#items + 1] = {
        text = label, bold = true, text_bgcolor = Blitbuffer.COLOR_LIGHT_GRAY, select_enabled = false,
    }
end

local function addCount(items, label, count, callback)
    items[#items + 1] = {
        text = label,
        mandatory = callback and T(_("%1 ›"), count) or tostring(count),
        select_enabled = callback ~= nil,
        callback = callback,
    }
end

local function wordItem(plugin, row, refresh, close)
    return {
        text = row.label, bold = true,
        mandatory = T(N_("%1 lookup ›", "%1 lookups ›", row.lookups), row.lookups),
        callback = function()
            plugin:run(function()
                Library.showProfile(plugin, row.key, refresh, { back_text = _("Back"), close_parent = close })
            end, true)
        end,
        hold_callback = function()
            plugin:run(function()
                local word = plugin:database():getWord(row.key)
                if word then Library.showTimeline(plugin, word, 0, close) end
            end, true)
        end,
    }
end

local function lookupItem(plugin, event, close)
    local excerpt = Words.clean(event.excerpt)
    return {
        text = excerpt ~= "" and T(_("%1 · %2"), event.label, excerpt) or event.label,
        -- @translators Date and time of a lookup, in the compact list row.
        mandatory = os.date(_("%Y-%m-%d %H:%M"), event.looked_up_at),
        mandatory_dim = true,
        callback = function()
            plugin:run(function() Library.showLookupEvent(plugin, event, close) end, true)
        end,
        hold_callback = function()
            plugin:run(function() Library.showLookupContext(plugin, event) end, true)
        end,
    }
end

local function addWords(items, heading, rows, plugin, refresh, close)
    if #rows == 0 then return end
    addHeading(items, heading)
    for _, row in ipairs(rows) do
        items[#items + 1] = wordItem(plugin, row, refresh, close)
    end
end

function BookStats.show(plugin)
    local document = plugin.ui.document
    if not document or type(document.file) ~= "string" or document.file == "" then
        plugin:notify(_("Open a book to see its statistics."))
        return
    end

    local props = plugin.ui.doc_props or {}
    local title = Words.clean(props.display_title or props.title)
    local overview_title = _("This book")
    local menu
    local in_detail, overview_page
    local function close()
        UIManager:close(menu)
    end
    local function showDetail(is_lookups, offset)
        local db = plugin:database()
        local fetch = is_lookups and db.bookLookups or db.bookWords
        local rows = fetch(db, document.file, title, DETAIL_PAGE_SIZE + 1, offset)
        local items = {}
        local function pageItem(label, next_offset)
            return {
                text = label,
                callback = function()
                    plugin:run(function() showDetail(is_lookups, next_offset) end, true)
                end,
            }
        end
        if offset > 0 then
            items[#items + 1] = pageItem(is_lookups and _("Newer lookups") or _("Previous words"),
                offset - DETAIL_PAGE_SIZE)
        end
        for index = 1, math.min(#rows, DETAIL_PAGE_SIZE) do
            local row = rows[index]
            items[#items + 1] = is_lookups and lookupItem(plugin, row, close) or wordItem(plugin, row, nil, close)
        end
        if #rows > DETAIL_PAGE_SIZE then
            items[#items + 1] = pageItem(is_lookups and _("Earlier lookups") or _("More words"),
                offset + DETAIL_PAGE_SIZE)
        end
        if #rows == 0 then
            items[#items + 1] = {
                text = is_lookups and _("No lookups recorded.") or _("No words looked up in this book."),
                dim = true, select_enabled = false,
            }
        end
        if not in_detail then overview_page = menu.page end
        in_detail = true
        menu.title = is_lookups and _("Lookups") or _("Unique words")
        menu.items_per_page = DETAIL_PAGE_SIZE + 2
        menu.single_line = not is_lookups
        menu.multilines_forced = is_lookups
        menu.multilines_show_more_text = false
        menu:switchItemTable(menu.title, items)
    end
    local function openDetail(is_lookups)
        return function()
            plugin:run(function() showDetail(is_lookups, 0) end, true)
        end
    end
    local function refresh()
        local summary = plugin:database():bookSummary(document.file, title)
        local items = {}
        if summary.lookups == 0 then
            items[#items + 1] = { text = _("No lookups in this book yet"), bold = true, select_enabled = false }
            items[#items + 1] = {
                text = _("Hold a word while reading to look it up."), dim = true, select_enabled = false,
            }
        else
            addHeading(items, _("Overview"))
            addCount(items, _("Lookups"), summary.lookups, openDetail(true))
            addCount(items, _("Unique words"), summary.unique_words, openDetail(false))
            addCount(items, _("Looked up again while known"), summary.known_relookups)
            if summary.title_matched_history > 0 then
                addCount(items, _("Imported lookups matched to this book"), summary.title_matched_history)
            end
            if summary.ambiguous_history > 0 then
                addCount(items, _("Imported lookups with an unclear book"), summary.ambiguous_history)
            end
            if summary.unknown_status > 0 then
                addCount(items, _("Imported lookups without word status"), summary.unknown_status)
            end

            addWords(items, _("Looked up more than once"), summary.repeats, plugin, refresh, close)
            addWords(items, _("Words looked up again while known"), summary.known_words, plugin, refresh, close)
            if #summary.chapters > 0 then
                addHeading(items, _("By chapter"))
                local no_chapter = _("No chapter recorded")
                for _, row in ipairs(summary.chapters) do
                    addCount(items, row.chapter ~= "" and row.chapter or no_chapter, row.lookups)
                end
            end
        end
        in_detail = false
        menu.title = overview_title
        menu.items_per_page = nil
        menu.single_line = true
        menu.multilines_forced = false
        menu.page = overview_page or menu.page or 1
        menu:switchItemTable(overview_title, items, -1)
    end
    menu = Menu:new{
        title = overview_title, subtitle = title ~= "" and title or nil,
        width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true, is_enable_shortcut = false,
        title_bar_left_icon = "chevron.left",
        with_bottom_line = true,
        line_color = Blitbuffer.COLOR_LIGHT_GRAY,
        single_line = true,
        onLeftButtonTap = function()
            if in_detail then
                plugin:run(refresh, true)
            else
                close()
                if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
            end
        end,
        onMenuHold = function(_, item)
            if item.hold_callback then item.hold_callback() end
            return true
        end,
    }
    refresh()
    ListChrome.hideSinglePagePager(menu)
    UIManager:show(menu)
end

return BookStats
