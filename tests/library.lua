local saved = {}
for _, name in ipairs({
    "ui/widget/menu", "ui/widget/buttondialog", "ui/widget/inputdialog", "ui/widget/textviewer",
    "ui/uimanager", "device", "lexiread/library",
}) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown
package.loaded["ui/widget/menu"] = {
    new = function(_, opts)
        local menu = { opts = opts, title = nil, items = nil }
        function menu:switchItemTable(title, items)
            self.title, self.items = title, items
        end
        return menu
    end,
}
package.loaded["ui/widget/buttondialog"] = { new = function(_, opts) return opts end }
package.loaded["ui/widget/inputdialog"] = { new = function(_, opts) return opts end }
package.loaded["ui/widget/textviewer"] = { new = function(_, opts) return opts end }
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function() end,
}
package.loaded["device"] = { screen = { getWidth = function() return 600 end, getHeight = function() return 800 end } }

local Library = require("lexiread/library")

local function pluginFor(db)
    return {
        database = function() return db end,
        run = function(_, action) return action() end,
    }
end

local function byText(items, text)
    for _, item in ipairs(items or {}) do
        if item.text == text then return item end
    end
end

do
    local db = {
        wordCount = function() return 0 end,
        list = function() error("An empty library should not query rows") end,
    }
    Library.show(pluginFor(db))
    assert(shown.title == "My words", shown.title)
    assert(shown.items[1].text == "No words yet", shown.items[1].text)
    assert(shown.items[2].text:find("Look up a word", 1, true))
    assert(shown.is_enable_shortcut == false, "Empty library rows must not advertise keyboard shortcuts")
end

do
    local db = {
        wordCount = function() return 4 end,
        list = function() return {} end,
    }
    Library.show(pluginFor(db))
    assert(shown.title == "My words")
    assert(byText(shown.items, "Search"))
    assert(byText(shown.items, "Show"))
    assert(byText(shown.items, "Sort"))
    assert(byText(shown.items, "No words match this view."))
    assert(byText(shown.items, "Clear search and filters"))
end

do
    local db = {
        wordCount = function() return 4 end,
        list = function()
            return {
                { key = "conundrum", label = "conundrum", lookup_count = 10, status = "known" },
                { key = "hidden", label = "hidden", lookup_count = 2, status = "ignored" },
            }
        end,
    }
    Library.show(pluginFor(db))
    local word = byText(shown.items, "conundrum")
    assert(word and word.mandatory == "10 · Known", word and word.mandatory)
    local hidden = byText(shown.items, "hidden")
    assert(hidden and hidden.mandatory == "2 · Hidden", hidden and hidden.mandatory)
    assert(shown.opts.items_per_page == 15, "Library data page and Menu page must align")
end

do
    local entries = {
        { looked_up_at = os.time{ year = 2026, month = 12, day = 8, hour = 21, min = 39 },
          book_title = "Book A", chapter = "Chapter 1", excerpt = "First sentence.", source = "reading" },
        { looked_up_at = os.time{ year = 2026, month = 12, day = 8, hour = 21, min = 40 },
          book_title = "Book A", chapter = "Chapter 1", excerpt = "Second sentence.", source = "reading" },
        { looked_up_at = os.time{ year = 2026, month = 12, day = 8, hour = 21, min = 41 },
          book_title = "Book A", chapter = "Chapter 2", excerpt = "Third sentence.", source = "reading" },
    }
    local text = Library.timeline_text(entries)
    assert(select(2, text:gsub("Book A", "")) == 1, "The book heading must appear once per group")
    assert(select(2, text:gsub("Chapter 1", "")) == 1, "Chapter 1 must appear once")
    assert(select(2, text:gsub("Chapter 2", "")) == 1, "Chapter 2 must appear once")
    assert(text:find("First sentence.", 1, true) and text:find("Third sentence.", 1, true))
end

for name, module in pairs(saved) do package.loaded[name] = module end
print("Library tests passed")
