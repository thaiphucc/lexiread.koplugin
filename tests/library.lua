local saved = {}
local modules = {
    "ui/widget/menu", "ui/widget/buttondialog", "ui/widget/inputdialog", "ui/widget/textviewer",
    "ui/uimanager", "device", "lexiread/library", "lexiread/listheader", "lexiread/lookuplist",
}
for _, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown, closed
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
package.loaded["lexiread/listheader"] = { new = function(_, opts) return opts end }
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function(_, widget) closed = widget end,
}
package.loaded["device"] = { screen = {
    getWidth = function() return 600 end,
    getHeight = function() return 800 end,
    scaleBySize = function(_, size) return size end,
} }

package.loaded["lexiread/lookuplist"] = {
    new = function(_, opts)
        function opts:onClose() closed = self end
        return opts
    end,
}

local Library = require("lexiread/library")

local function pluginFor(db, document)
    return {
        document = document,
        database = function() return db end,
        run = function(_, action) return action() end,
        notify = function() end,
    }
end

local function byText(items, text)
    for item_index, item in ipairs(items or {}) do
        if item.text == text then return item end
    end
end

do
    local db = {
        wordCount = function() return 0 end,
        list = function() error("An empty library should not query rows") end,
    }
    Library.show(pluginFor(db, nil))
    assert(shown.title == "My words", shown.title)
    assert(shown.items[1].text == "No words yet", shown.items[1].text)
    assert(shown.items[2].text:find("Hold a word", 1, true), "No-book empty state must be actionable")
    assert(shown.opts.is_enable_shortcut == false, "Library must not advertise row shortcuts")
    assert(type(shown.opts.onLeftButtonTap) == "function", "Hardware Menu key must reach LexiRead Back")
end

do
    local db = {
        wordCount = function() return 4 end,
        list = function() return {} end,
    }
    Library.show(pluginFor(db))
    assert(shown.title == "My words")
    local actions = shown.opts.custom_title_bar.actions
    for _, label in ipairs({ "Search", "Filter", "Sort" }) do
        assert(byText(actions, label) and not byText(shown.items, label))
    end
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
    assert(word and word.mandatory == "10 lookups · Known", word and word.mandatory)
    local hidden = byText(shown.items, "hidden")
    assert(hidden and hidden.mandatory == "2 lookups · Hidden", hidden and hidden.mandatory)
    assert(shown.opts.items_per_page == 15, "Library data page and Menu page must align")
end

do
    local offsets = {}
    local db = {
        wordCount = function() return 40 end,
        list = function(_, _, _, _, limit, offset)
            offsets[#offsets + 1] = { limit = limit, offset = offset }
            local rows = {}
            for i = 1, limit do
                local n = offset + i
                if n <= 40 then
                    rows[#rows + 1] = { key = "w" .. n, label = "word" .. n, lookup_count = n, status = "tracked" }
                end
            end
            return rows
        end,
    }
    Library.show(pluginFor(db))
    assert(#shown.items <= shown.opts.items_per_page, "First page must fit one native page")
    assert(offsets[1].limit == 14 and offsets[1].offset == 0)
    local more = byText(shown.items, "More words")
    assert(more, "A full first page must expose More")
    more.callback()
    assert(offsets[2].limit == 14 and offsets[2].offset == 13)
    assert(#shown.items == 15, "A middle page must use the available native rows exactly")
    assert(byText(shown.items, "Previous words") and byText(shown.items, "More words"))
    assert(#shown.items <= shown.opts.items_per_page, "A middle page must fit one native page")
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

do
    local long = "Another reader understood the conundrum immediately"
    local shortened = Library.timeline_text({
        { looked_up_at = os.time(), book_title = "Book", chapter = "", excerpt = long, source = "reading" },
    })
    assert(shortened:find("immediately", 1, true), "Short snippets must stay complete")
    local clipped = Library.timeline_text({
        { looked_up_at = os.time(), book_title = "Book", chapter = "",
          excerpt = long .. " without any further pause for thought at all", source = "reading" },
    })
    assert(not clipped:find("immediat%.%.%.", 1, true), "Clipping must not split a word")
end

do
    local long = "Another reader understood the conundrum immediately without pausing"
    local db = {
        timeline = function() return {
            { looked_up_at = os.time{ year = 2026, month = 12, day = 9, hour = 11, min = 20 },
              book_title = "Book", chapter = "", excerpt = long, source = "reading" },
        } end,
    }
    Library.showTimeline(pluginFor(db), { key = "conundrum", label = "conundrum", lookup_count = 1 }, 0)
    local timeline = shown
    local event = timeline.fetch(0, 4)[1]
    assert(timeline.headline(event) == "Book" and event.excerpt == long,
        "Book title and untruncated context must reach separate rendering roles")
    timeline.preview(event)
    assert(shown.title == "Book" and shown.text:find(long, 1, true))
    assert(shown.buttons_table[1][1].text == "Back")
    timeline.activate(event, timeline)
    assert(shown.title == "Book" and shown.text:find(long, 1, true))
    assert(shown.text:find("No book path was saved", 1, true) and shown.buttons_table[1][1].text == "Cancel")
    local options = shown
    options.buttons_table[1][1].callback()
    assert(closed == options, "Cancel must dismiss the options without closing history")
end

do
    local when = os.time{ year = 2026, month = 12, day = 9, hour = 11, min = 20 }
    local event = { book_title = "Book", author = "Author", chapter = "Chapter <3>", excerpt = "A <long> quote & more.",
        looked_up_at = when, book_path = "/book.epub", locator = "page:3" }
    local db = { timeline = function() return { event } end }
    local plugin = pluginFor(db, {})
    local jumped
    plugin.ui = {
        document = { file = event.book_path, getPageCount = function() return 7 end },
        paging = { onGotoPage = function(_, page) jumped = page end },
    }
    local origin_closed = false
    Library.showTimeline(plugin, { key = "quote", label = "Quote", lookup_count = 1 }, 0,
        function() origin_closed = true end)
    local timeline = shown
    local row = assert(timeline.fetch(0, 4)[1])
    timeline.activate(row, timeline)
    assert(not jumped and not origin_closed, "Selecting a lookup must wait for explicit consent")
    assert(shown.title == "Book" and shown.text:find("Chapter &lt;3&gt;", 1, true))
    assert(shown.text:find("A &lt;long&gt; quote &amp; more.", 1, true))
    local open = shown.buttons_table[1][1]
    assert(open.text == "Open passage")
    open.callback()
    assert(jumped == 3 and origin_closed and closed == timeline)
end

do
    local word = { key = "conundrum", label = "conundrum", lookup_count = 1, status = "tracked" }
    local db = {
        wordCount = function() return 1 end,
        list = function() return { word } end,
        timeline = function(_, key)
            assert(key == word.key)
            return {}
        end,
    }
    Library.show(pluginFor(db))
    local library = shown
    local row = assert(byText(library.items, word.label))
    assert(row.help_body and row.help_body:find("profile", 1, true), "Hold must expose contextual help")
    assert(row.hold_callback)
    row.hold_callback()
    assert(shown.title == "Lookups for conundrum", "The existing hold action remains available")
    local timeline = shown
    timeline:onClose()
    assert(closed == timeline, "Back from the hold shortcut leaves My words open")
end

do
    local db = {
        timeline = function() return {} end,
    }
    Library.showTimeline(pluginFor(db), { key = "conundrum", label = "conundrum", lookup_count = 0 }, 0)
    assert(shown.total == 0 and #shown.fetch(0, 4) == 0)
    assert(type(shown.onClose) == "function")
end

do
    local db = {
        wordCount = function() return 4 end,
        list = function() return {} end,
    }
    Library.show(pluginFor(db))
    local filter = byText(shown.opts.custom_title_bar.actions, "Filter")
    assert(filter, "My words must expose a Filter control")
    filter.callback()
    assert(shown.title == "Filter words", shown.title)
    assert(byText(shown.buttons, "Learning") or (shown.buttons[1] and shown.buttons[1][1].text == "All"))
end

do
    local now = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 }
    local db = {
        getWord = function()
            return { key = "conundrum", label = "conundrum", status = "tracked",
                lookup_count = 4, last_lookup = now, first_lookup = now }
        end,
        bestDefinition = function() return "A difficult problem & a riddle.", "en-en" end,
        latestExcerpt = function() return "The committee faced a <conundrum> and asked for help." end,
        bookCount = function() return 2 end,
        getSetting = function(_, key) return key == "lookup_threshold" and 3 or nil end,
        setStatus = function() end,
    }
    local plugin = {
        document = {},
        database = function() return db end,
        hintDictionary = function() return "en-en" end,
        hintFor = function() return nil end,
        run = function(_, action) return action() end,
        notify = function() end,
        updateMark = function() end,
        createCards = function() end,
        showLexiReadMenu = function() shown.back_to_lexiread = true end,
    }
    Library.showProfile(plugin, "conundrum")
    assert(shown.title == "conundrum")
    assert(shown.text_format == "html" and shown.text:find("<strong>Learning</strong>", 1, true))
    assert(shown.text:find("A difficult problem &amp; a riddle.", 1, true), shown.text)
    assert(shown.text:find("<blockquote", 1, true) and shown.text:find("&lt;conundrum&gt;", 1, true), shown.text)
    assert(shown.text:find("Reading context", 1, true), shown.text)
    assert(shown.text:find("No short hint in the selected Word Wise dictionary.", 1, true), shown.text)
    local buttons = shown.buttons_table
    assert(buttons[1][1].text == "Lookup history")
    assert(buttons[2][1].text == "Mark as known" and buttons[2][2].text == "Hide this word")
    assert(buttons[3][1].text == "Back to LexiRead")
    buttons[3][1].callback()
    assert(shown.back_to_lexiread, "The profile must return to LexiRead")
end

do
    local now = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 }
    local db = {
        getWord = function()
            return { key = "conundrum", label = "conundrum", status = "tracked",
                lookup_count = 1, last_lookup = now, first_lookup = now }
        end,
        bestDefinition = function() return "A difficult problem.", "en-en" end,
        latestExcerpt = function() return nil end,
        bookCount = function() return 1 end,
        getSetting = function(_, key) return key == "lookup_threshold" and 3 or nil end,
        setStatus = function() end,
    }
    local plugin = {
        document = {},
        database = function() return db end,
        hintDictionary = function() return "en-en" end,
        autoHintFor = function() return "a useful short hint" end,
        run = function(_, action) return action() end,
        notify = function() end,
        updateMark = function() end,
        createCards = function() end,
    }
    Library.showProfile(plugin, "conundrum")
    assert(shown.text:find("2 more lookups to reach your hint threshold.", 1, true), shown.text)
    assert(shown.text:find("Automatic hint is on.", 1, true), shown.text)
end

do
    local now = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 }
    local db = {
        getWord = function()
            return { key = "conundrum", label = "conundrum", status = "known",
                lookup_count = 4, last_lookup = now, first_lookup = now }
        end,
        bestDefinition = function() return "The saved full definition.", "old-dictionary" end,
        latestExcerpt = function() return "An older saved sentence." end,
        bookCount = function() return 1 end,
        getSetting = function(_, key) return key == "lookup_threshold" and 3 or nil end,
        setStatus = function() end,
    }
    local plugin = {
        document = {},
        database = function() return db end,
        hintDictionary = function() return "en-en" end,
        run = function(_, action) return action() end,
        notify = function() end,
        updateMark = function() end,
        createCards = function() end,
    }
    Library.showProfile(plugin, "conundrum")
    assert(shown.text:find("The saved full definition.", 1, true), shown.text)
    assert(not shown.text:find("No definition saved yet", 1, true), shown.text)
end

do
    local now = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 }
    local db = {
        getWord = function()
            return { key = "conundrum", label = "conundrum", status = "tracked",
                lookup_count = 4, last_lookup = now, first_lookup = now }
        end,
        bestDefinition = function() return "A saved definition from an old dictionary.", "old-dictionary" end,
        latestExcerpt = function() return "An older reading context is still useful." end,
        bookCount = function() return 1 end,
        getSetting = function(_, key) return key == "lookup_threshold" and 3 or nil end,
        setStatus = function() end,
    }
    local plugin = {
        database = function() return db end,
        hintDictionary = function() return nil end,
        run = function(_, action) return action() end,
        notify = function() end,
        updateMark = function() end,
        createCards = function() end,
    }
    Library.showProfile(plugin, "conundrum")
    assert(shown.title:find("conundrum", 1, true), "The profile must work without an open book")
    assert(shown.text:find("A saved definition from an old dictionary.", 1, true), shown.text)
    assert(shown.text:find("Reading context", 1, true), shown.text)
    assert(not shown.text:find("old-dictionary", 1, true), shown.text)
    assert(shown.text:find("Choose a definition dictionary", 1, true), shown.text)
end

do
    local event = {
        id = 51, book_title = "Book", excerpt = "The canoe rested on the bank beside the water.",
        looked_up_at = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 },
    }
    local db = {
        lookupSense = function(_, event_id, preferred)
            assert(event_id == 51 and preferred == "en-en")
            return "sloping land beside a river <shore>"
        end,
    }
    local setting = 1
    local plugin = {
        database = function() return db end,
        setting = function(_, key, default)
            return key == "contextual_sense" and setting or default
        end,
        hintDictionary = function() return "en-en" end,
        run = function(_, action) return action() end,
    }
    Library.showLookupContext(plugin, event)
    assert(not shown.text:find("Sense in this lookup", 1, true),
        "Contextual sense must stay hidden while Off")
    setting = 2
    Library.showLookupContext(plugin, event)
    assert(shown.text:find("Sense in this lookup", 1, true), shown.text)
    assert(shown.text:find("sloping land beside a river &lt;shore&gt;", 1, true), shown.text)
end

do
    local now = os.time{ year = 2026, month = 12, day = 8, hour = 22, min = 0 }
    local db = {
        getWord = function()
            return { key = "bank", label = "bank", status = "tracked",
                lookup_count = 4, last_lookup = now, first_lookup = now }
        end,
        bestDefinition = function() return "A bank definition.", "en-en" end,
        latestLookupSense = function(_, key, preferred)
            assert(key == "bank" and preferred == "en-en")
            return "sloping land beside water <bank>"
        end,
        latestExcerpt = function() return "The bank was steep." end,
        bookCount = function() return 1 end,
        getSetting = function(_, key) return key == "lookup_threshold" and 3 or nil end,
    }
    local function profilePlugin(setting)
        return {
            database = function() return db end,
            setting = function(_, key, default)
                return key == "contextual_sense" and setting or default
            end,
            hintDictionary = function() return "en-en" end,
            hintFor = function() return nil end,
            run = function(_, action) return action() end,
            notify = function() end,
            updateMark = function() end,
            createCards = function() end,
        }
    end
    Library.showProfile(profilePlugin(1), "bank")
    assert(not shown.text:find("Sense in latest lookup", 1, true),
        "Profile must not show contextual sense when setting is Off")
    Library.showProfile(profilePlugin(2), "bank")
    assert(shown.text:find("Sense in latest lookup", 1, true), shown.text)
    assert(shown.text:find("sloping land beside water &lt;bank&gt;", 1, true), shown.text)
end

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("Library tests passed")
