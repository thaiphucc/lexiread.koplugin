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

local function addHeading(items, label)
    items[#items + 1] = {
        text = label, bold = true, text_bgcolor = Blitbuffer.COLOR_LIGHT_GRAY, select_enabled = false,
    }
end

local function addCount(items, label, count)
    items[#items + 1] = { text = label, mandatory = tostring(count), select_enabled = false }
end

local function addWords(items, heading, rows, plugin, refresh)
    if #rows == 0 then return end
    addHeading(items, heading)
    for row_index, row in ipairs(rows) do
        items[#items + 1] = {
            text = row.label, bold = true,
            mandatory = T(N_("%1 lookup ›", "%1 lookups ›", row.lookups), row.lookups),
            callback = function()
                plugin:run(function() Library.showProfile(plugin, row.key, refresh) end, true)
            end,
        }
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
    local menu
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
            addCount(items, _("Lookups"), summary.lookups)
            addCount(items, _("Unique words"), summary.unique_words)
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

            addWords(items, _("Looked up more than once"), summary.repeats, plugin, refresh)
            addWords(items, _("Words looked up again while known"), summary.known_words, plugin, refresh)
            if #summary.chapters > 0 then
                addHeading(items, _("By chapter"))
                local no_chapter = _("No chapter recorded")
                for _, row in ipairs(summary.chapters) do
                    addCount(items, row.chapter ~= "" and row.chapter or no_chapter, row.lookups)
                end
            end
        end
        menu:switchItemTable(_("This book"), items)
    end
    menu = Menu:new{
        title = _("This book"), subtitle = title ~= "" and title or nil,
        width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true, is_enable_shortcut = false,
        title_bar_left_icon = "chevron.left",
        with_bottom_line = true,
        line_color = Blitbuffer.COLOR_LIGHT_GRAY,
        single_line = true,
        onLeftButtonTap = function(self)
            UIManager:close(self)
            if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end,
    }
    refresh()
    ListChrome.hideSinglePagePager(menu)
    UIManager:show(menu)
end

return BookStats
