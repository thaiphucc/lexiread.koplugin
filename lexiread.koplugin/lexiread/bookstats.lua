local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local UIManager = require("ui/uimanager")
local _ = require("gettext")

local Library = require("lexiread/library")
local Words = require("lexiread/words")
local BookStats = {}

local function addCount(items, label, count)
    items[#items + 1] = { text = label, mandatory = tostring(count) }
end

local function addWords(items, heading, rows, plugin)
    if #rows == 0 then return end
    items[#items + 1] = { text = heading, bold = true }
    for _, row in ipairs(rows) do
        items[#items + 1] = {
            text = row.label, mandatory = tostring(row.lookups),
            callback = function()
                plugin:run(function() Library.showProfile(plugin, row.key) end, true)
            end,
        }
    end
end

function BookStats.show(plugin)
    local document = plugin.ui.document
    if not document or type(document.file) ~= "string" or document.file == "" then
        plugin:notify(_("Open a book to view its lookup statistics."))
        return
    end

    local props = plugin.ui.doc_props or {}
    local title = Words.clean(props.display_title or props.title)
    local summary = plugin:database():bookSummary(document.file, title)
    local items = {}
    addCount(items, _("Lookups"), summary.lookups)
    addCount(items, _("Unique words"), summary.unique_words)
    addCount(items, _("Lookups of words already marked known"), summary.known_relookups)
    if summary.title_matched_history > 0 then
        addCount(items, _("Imported lookups matched by title"), summary.title_matched_history)
    end
    if summary.ambiguous_history > 0 then
        addCount(items, _("Unassigned imported lookups sharing this title"), summary.ambiguous_history)
    end
    if summary.unknown_status > 0 then
        addCount(items, _("Earlier lookups without recorded word status"), summary.unknown_status)
    end

    addWords(items, _("Most repeated words"), summary.repeats, plugin)
    addWords(items, _("Words looked up again while known"), summary.known_words, plugin)
    if #summary.chapters > 0 then
        items[#items + 1] = { text = _("Lookups by chapter"), bold = true }
        for _, row in ipairs(summary.chapters) do
            addCount(items, row.chapter ~= "" and row.chapter or _("No chapter recorded"), row.lookups)
        end
    end

    local menu = Menu:new{
        title = _("This book"), subtitle = title ~= "" and title or nil,
        width = Screen:getWidth(), height = Screen:getHeight(),
        is_popout = false, is_borderless = true,
    }
    menu:switchItemTable(nil, items)
    UIManager:show(menu)
end

return BookStats
