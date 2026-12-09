local saved = {}
for name_index, name in ipairs({ "ui/widget/menu", "ui/uimanager", "device", "lexiread/library", "lexiread/bookstats" }) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown
package.loaded["ui/widget/menu"] = {
    new = function(_, opts)
        local menu = { opts = opts }
        function menu:switchItemTable(title, items) self.title, self.items = title, items end
        return menu
    end,
}
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function() end,
}
package.loaded["device"] = { screen = { getWidth = function() return 600 end, getHeight = function() return 800 end } }
local profile_calls = {}
package.loaded["lexiread/library"] = {
    showProfile = function(_, key, on_change) profile_calls[#profile_calls + 1] = { key = key, on_change = on_change } end,
}
local BookStats = require("lexiread/bookstats")

local function byText(items, text)
    for item_index, item in ipairs(items or {}) do
        if item.text == text then return item end
    end
end

local function pluginFor(summary)
    return {
        ui = { document = { file = "/books/alice.epub" }, doc_props = { display_title = "Alice" } },
        database = function() return { bookSummary = function() return summary end } end,
        run = function(_, action) return action() end,
        notify = function() end,
    }
end

do
    BookStats.show(pluginFor({
        lookups = 0, unique_words = 0, known_relookups = 0, repeats = {}, chapters = {}, known_words = {},
        title_matched_history = 0, ambiguous_history = 0, unknown_status = 0,
    }))
    assert(shown.title == "This book")
    assert(shown.items[1].text == "No lookups in this book yet", shown.items[1].text)
    assert(shown.items[1].select_enabled == false)
    assert(shown.items[2].text:find("Hold a word", 1, true))
    assert(shown.opts.is_enable_shortcut == false)
end

do
    BookStats.show(pluginFor({
        lookups = 5, unique_words = 3, known_relookups = 2,
        repeats = { { key = "conundrum", label = "conundrum", lookups = 3 } },
        known_words = { { key = "conundrum", label = "conundrum", lookups = 2 } },
        chapters = { { chapter = "Chapter 1", lookups = 4 }, { chapter = "", lookups = 1 } },
        title_matched_history = 1, ambiguous_history = 0, unknown_status = 0,
    }))
    local lookups = byText(shown.items, "Lookups")
    assert(lookups and lookups.mandatory == "5" and lookups.select_enabled == false)
    assert(byText(shown.items, "Looked up again while known").mandatory == "2")
    local heading = byText(shown.items, "Looked up more than once")
    assert(heading and heading.select_enabled == false and heading.text_bgcolor)
    local word = byText(shown.items, "conundrum")
    assert(word and word.callback and word.mandatory == "3 lookups ›", "A repeated word must look actionable")
    word.callback()
    assert(profile_calls[1] and profile_calls[1].key == "conundrum")
    assert(profile_calls[1].on_change, "Changing a word from stats must refresh the report")
    assert(byText(shown.items, "By chapter").select_enabled == false)
    assert(byText(shown.items, "Chapter 1").mandatory == "4")
    assert(byText(shown.items, "No chapter recorded").mandatory == "1")
    assert(byText(shown.items, "Overview").select_enabled == false)
    assert(not byText(shown.items, "Back to LexiRead") and not byText(shown.items, "Close"))
    assert(shown.opts.title_bar_left_icon == "chevron.left")
    assert(shown.opts.is_enable_shortcut == false)
    assert(type(shown.opts.onLeftButtonTap) == "function", "Hardware Menu key must reach LexiRead Back")
end

do
    local plugin = {
        ui = { document = nil },
        notify = function() end,
    }
    BookStats.show(plugin)
end

for name, module in pairs(saved) do package.loaded[name] = module end
print("Book stats tests passed")
