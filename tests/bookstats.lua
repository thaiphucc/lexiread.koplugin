local saved = {}
for name_index, name in ipairs({ "ui/widget/menu", "ui/uimanager", "device", "lexiread/library", "lexiread/bookstats", "lexiread/lookuplist" }) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown
local closed
package.loaded["ui/widget/menu"] = {
    new = function(_, opts)
        opts.opts = { is_enable_shortcut = opts.is_enable_shortcut, title_bar_left_icon = opts.title_bar_left_icon,
            onLeftButtonTap = opts.onLeftButtonTap }
        function opts:switchItemTable(title, items, itemnumber)
            self.title, self.items = title, items
            if itemnumber ~= -1 then self.page = 1 end
        end
        return opts
    end,
}
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function(_, widget) closed = widget end,
}
package.loaded["device"] = { screen = { getWidth = function() return 600 end, getHeight = function() return 800 end } }
local profile_calls = {}
local event_calls, contexts, timelines = {}, {}, {}
package.loaded["lexiread/library"] = {
    showProfile = function(_, key, on_change, options)
        profile_calls[#profile_calls + 1] = { key = key, on_change = on_change, options = options }
    end,
    showLookupEvent = function(_, event, close)
        event_calls[#event_calls + 1] = { event = event, close = close }
    end,
    showLookupContext = function(_, event) contexts[#contexts + 1] = event end,
    showTimeline = function(_, word) timelines[#timelines + 1] = word end,
}
package.loaded["lexiread/lookuplist"] = {
    new = function(_, opts)
        function opts:onClose() closed = self end
        return opts
    end,
}
local BookStats = require("lexiread/bookstats")
local sqlite = require("lua-ljsqlite3/init")
local Store = require("lexiread/store")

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
    local db = Store.open(sqlite, ":memory:", 100)
    local path = "/books/alice.epub"
    assert(db:importHistory({
        { word = "Curious", time = 90, title = "Alice" },
        { word = "Elsewhere", time = 91, title = "Other" },
    }) == 2)
    assert(db:recordReadingLookup{
        word = "Curious", time = 110, path = path, title = "Earlier title",
        chapter = "Down the Rabbit-Hole", excerpt = "It was a curious sight.", locator = "saved-position",
    })
    assert(db:recordReadingLookup{ word = "Curiouser", time = 110, path = path, title = "Alice" })
    assert(db:recordReadingLookup{ word = "Other", time = 112, path = "/books/other.epub", title = "Other" })

    local summary = db:bookSummary(path, "Alice")
    local newest = db:bookLookups(path, "Alice", 2, 0)
    local earlier = db:bookLookups(path, "Alice", 2, 2)
    assert(#newest == 2 and #earlier == 1 and #newest + #earlier == summary.lookups)
    assert(newest[1].label == "Curiouser" and newest[2].label == "Curious", "Equal timestamps sort newest ID first")
    assert(newest[2].excerpt == "It was a curious sight." and newest[2].locator == "saved-position")
    assert(earlier[1].source == "history" and earlier[1].book_path == "" and earlier[1].locator == "")
    local first_words = db:bookWords(path, "Alice", 1, 0)
    local later_words = db:bookWords(path, "Alice", 2, 1)
    assert(#first_words == 1 and #later_words == 1 and #first_words + #later_words == summary.unique_words)
    assert(first_words[1].key == "curious" and first_words[1].lookups == 2)
    assert(later_words[1].key == "curiouser" and later_words[1].lookups == 1)

    assert(db:recordReadingLookup{ word = "Curious", time = 113, path = "/books/second-alice.epub", title = "Alice" })
    assert(#db:bookLookups(path, "Alice", 10, 0) == 2)
    assert(db:bookWords(path, "Alice", 10, 0)[1].lookups == 1)
    db:close()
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
    assert(lookups and lookups.mandatory == "5 ›" and lookups.callback)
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
    local db = Store.open(sqlite, ":memory:", 100)
    local path = "/books/alice.epub"
    assert(db:importHistory({ { word = "Curious", time = 90, title = "Alice" } }) == 1)
    for i = 1, 8 do
        assert(db:recordReadingLookup{ word = "Word" .. i, time = 100 + i, path = path, title = "Alice" })
    end
    assert(db:recordReadingLookup{
        word = "Curious", time = 110, path = path, title = "Alice", excerpt = "It was a curious sight.",
    })
    local plugin = pluginFor()
    plugin.database = function() return db end
    BookStats.show(plugin)
    local menu = shown
    menu.page = 2
    byText(menu.items, "Lookups").callback()
    local detail = shown
    assert(detail.title == "Lookups" and menu.title == "This book" and detail.total == 10)
    local first = detail.fetch(0, 6)
    local earlier = detail.fetch(6, 6)
    assert(#first == 6 and #earlier == 4)
    local newest = first[1]
    assert(detail.headline(newest) == "Curious" and newest.excerpt == "It was a curious sight.")
    detail.preview(newest)
    assert(contexts[1].excerpt == newest.excerpt)
    detail.activate(newest, detail)
    assert(event_calls[1].event.excerpt == newest.excerpt)
    detail.activate(earlier[4], detail)
    assert(event_calls[2].event.source == "history" and event_calls[2].event.locator == "")
    detail:onClose()
    assert(closed == detail and menu.page == 2)

    byText(menu.items, "Unique words").callback()
    assert(menu.title == "Unique words")
    local word = assert(byText(menu.items, "Curious"))
    assert(word.mandatory == "2 lookups ›")
    word.callback()
    assert(profile_calls[2].key == "curious" and profile_calls[2].options.back_text == "Back")
    assert(word.help_body and word.help_body:find("history", 1, true))
    assert(word.hold_callback)
    word.hold_callback()
    assert(timelines[1].key == "curious" and timelines[1].lookup_count == 2)
    byText(menu.items, "More words").callback()
    assert(byText(menu.items, "Word8") and not byText(menu.items, "Curious"))
    menu:onLeftButtonTap()
    assert(menu.title == "This book" and menu.page == 2)
    event_calls[2].close()
    assert(closed == menu, "A successful passage jump should close the whole book stats surface")
    db:close()
end

do
    local plugin = {
        ui = { document = nil },
        notify = function() end,
    }
    BookStats.show(plugin)
end

for _, name in ipairs({ "ui/widget/menu", "ui/uimanager", "device", "lexiread/library", "lexiread/bookstats", "lexiread/lookuplist" }) do
    package.loaded[name] = saved[name]
end
print("Book stats tests passed")
