local saved = {}
local modules = { "device", "lexiread/listheader", "lexiread/review",
    "ui/widget/menu", "ui/widget/textviewer", "ui/uimanager", "ui/time" }
for _, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown, clock = nil, 100
local function model(_, opts) return opts end
package.loaded["ui/widget/menu"] = { new = function(_, opts)
    function opts:onMenuSelect(item)
        if item.select_enabled == false then return true end
        if item.callback then item.callback() end
        -- Real Menu:onMenuSelect calls this after every leaf row.
        if self.close_callback then self.close_callback() end
        return true
    end
    function opts:onCloseWidget() end
    return opts
end, onCloseWidget = function() end }
package.loaded["ui/widget/textviewer"] = { new = model }
package.loaded["lexiread/listheader"] = { new = model }
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function(_, widget)
        if widget and widget.onCloseWidget then widget:onCloseWidget() end
        if shown == widget then shown = nil end
    end,
}
package.loaded["device"] = { screen = { getWidth = function() return 600 end, getHeight = function() return 800 end, scaleBySize = function(_, n) return n end } }
package.loaded["ui/time"] = { now = function() return clock end }
local Review = require("lexiread/review")

local function card(label, reviews)
    return {
        key = label, label = label, dictionary = "en-en", definition = "A saved definition.",
        due_at = 0, reviews = reviews or 0, excerpt = "Example <from> the book.",
        stability = reviews and reviews > 0 and 1.5 or nil,
        difficulty = reviews and reviews > 0 and 4.25 or nil,
        last_review = reviews and reviews > 0 and 0 or nil,
    }
end

local function fixture(cards, settings)
    local store, notices = {}, {}
    settings = settings or {}
    local plugin = {
        database = function() return store end,
        hintDictionary = function() return "lexiread-hints" end,
        reviewDictionary = function() return "Selected dictionary" end,
        reviewSettings = function() return settings end,
        run = function(_, action) return action() end,
        notify = function(_, text) notices[#notices + 1] = text end,
        showLexiReadMenu = function(self) self.back = true end,
    }
    function store:dueCount(now, day_start, max_new)
        self.count_args = { now = now, day_start = day_start, max_new = max_new }
        return math.min(#cards, max_new >= 0 and max_new or #cards)
    end
    function store:cardCount() return #cards + 1 end
    function store:newCardsWaiting() return self.waiting or 0 end
    function store:dueCards(_, day_start, max_new, limit, offset, order)
        self.cards_args = { day_start = day_start, max_new = max_new, limit = limit, offset = offset, order = order }
        local page = {}
        local last = math.min(offset + limit, #cards)
        if max_new >= 0 then last = math.min(last, offset + max_new) end
        for i = offset + 1, last do page[#page + 1] = cards[i] end
        return page
    end
    function store:reviewCard(key)
        if self.reject_card then return end
        for _, entry in ipairs(cards) do if entry.key == key then return entry end end
    end
    function store:reviewEntry(key, preferred, fallback)
        assert(key and preferred == "Selected dictionary" and fallback == "en-en")
        self.reads = (self.reads or 0) + 1
        return "First definition.\nSecond definition & example.", preferred, "Short hint"
    end
    function store:gradeCard(entry)
        for index, current in ipairs(cards) do
            if current.key == entry.key then
                self.graded = table.remove(cards, index)
                return true
            end
        end
    end
    function store:undoGrade(entry)
        assert(entry == self.graded)
        table.insert(cards, 1, entry)
        self.graded = nil
        return true
    end
    return plugin, store, notices
end

do
    local plugin, store = fixture({ card("first", 1), card("second") })
    local session = Review.show(plugin)
    assert(shown == session.list and not store.reads)
    assert(type(session.list.onLeftButtonTap) == "function", "Hardware Menu key must preserve Review")
    assert(shown.item_table[1].text == "first" and shown.item_table[1].mandatory == "Due ›")
    assert(shown.item_table[2].text == "second" and shown.item_table[2].mandatory == "New ›")
    assert(not session.list.close_callback,
        "KOReader calls close_callback after every leaf row; it must not end Review")
    session.list:onMenuSelect(shown.item_table[2])
    assert(shown.title == "second" and shown.text_format == "html")
    assert(shown.text:find("First definition.<br/>Second definition &amp; example.", 1, true))
    assert(shown.text:find("Example &lt;from&gt; the book.", 1, true))
    assert(shown.text:find("Dictionary: Selected dictionary", 1, true))
    assert(store.reads == 1)
    local grade = shown.buttons_table[2][1]
    assert(grade.text:find("Good", 1, true))
    grade.callback()
    assert(not store.graded, "The tap that opened a word must not grade it")
    clock = clock + 1
    grade.callback()
    assert(store.graded.key == "second" and shown == session.list and #shown.item_table == 1)
    assert(shown.item_table[1].text == "first", "Grading a selected word must leave the other word due")
    local undo = shown.custom_title_bar.actions[1]
    assert(undo.text:find("Undo last grade", 1, true))
    undo.callback()
    assert(shown.item_table[1].text == "second" and not shown.custom_title_bar.actions)
    session.list.custom_title_bar.title_options.close_callback()
    assert(not plugin.review_session)
    assert(not session.list, "Closing Review must release its list")
end

do
    local plugin = fixture({ card("first") })
    local session = Review.show(plugin)
    session.list:onMenuSelect(session.list.item_table[1])
    assert(session.viewer, "Selecting a due row must open the full entry")
    session.viewer.buttons_table[3][1].callback()
    assert(plugin.review_session == session, "Back to Review must preserve the session")
    assert(session.list, "Back to Review must keep the list underneath")
    session.list:onMenuSelect(session.list.item_table[1])
    session.viewer.close_callback()
    assert(not plugin.review_session, "Closing the detail must end the Review session")
    assert(not session.viewer, "Closing the detail must release the viewer")
end

do
    local plugin, store = fixture({ card("first") })
    local session = Review.show(plugin)
    shown.item_table[1].callback()
    clock = clock + 1
    store.waiting = 2
    shown.buttons_table[2][1].callback()
    assert(shown.item_table[1].text == "Daily new-card limit reached")
    shown.custom_title_bar.title_options.left_icon_tap_callback()
    assert(plugin.back and not session.list)
    assert(Review.show(plugin) == session)
    assert(shown.item_table[1].text == "Daily new-card limit reached")
    shown.custom_title_bar.actions[1].callback()
    assert(shown.item_table[1].text == "first")
end

do
    local cards = {}
    for i = 1, 52 do cards[i] = card("word " .. i) end
    local plugin, store, notices = fixture(cards, { new_per_day = -1 })
    local session = Review.show(plugin)
    assert(shown.item_table[51].text == "Next group")
    shown.item_table[51].callback()
    assert(shown.item_table[1].text == "Previous group" and shown.item_table[2].text == "word 51")
    store.reject_card = true
    shown.item_table[2].callback()
    assert(not session.viewer and #notices == 1)
    assert(shown.item_table[2].text == "word 51")
end


do
    local plugin, store = fixture({ card("first", 1), card("second") }, {
        show_context = 0, show_dictionary = 0, show_hint = 1, card_mode = 1,
    })
    local session = Review.show(plugin)
    session.list:onMenuSelect(session.list.item_table[1])
    assert(shown.text:find("Short hint", 1, true), "The optional short hint must appear")
    assert(not shown.text:find("Reading context", 1, true), "Reading context must be hideable")
    assert(not shown.text:find("Dictionary:", 1, true), "Dictionary name must be hideable")
    assert(shown.buttons_table[1][1].text:find("Again", 1, true))
end

do
    local plugin = fixture({ card("first") }, { card_mode = 2 })
    local session = Review.show(plugin)
    session.list:onMenuSelect(session.list.item_table[1])
    assert(not shown.text:find("A saved definition.", 1, true), "Recall mode hides the answer first")
    assert(shown.buttons_table[1][1].text == "Show answer")
    shown.buttons_table[1][1].callback()
    assert(shown.text:find("First definition.", 1, true), "Show answer reveals the full entry")
    assert(shown.buttons_table[1][1].text:find("Again", 1, true), "Grade buttons appear after reveal")
end

do
    local cards = {}
    for i = 1, 52 do cards[i] = card("word " .. i) end
    local plugin, store = fixture(cards, { session_size = 10 })
    local session = Review.show(plugin)
    assert(#shown.item_table == 10, "A session cap limits the visible group")
    assert(shown.item_table[10].text == "word 10")
    assert(not shown.item_table[11], "A capped session must not show a next group")
end

do
    local plugin, store = fixture({ card("first"), card("second") }, {
        new_per_day = -1, day_start = 4, order = 2, show_intervals = 0,
    })
    local session = Review.show(plugin)
    assert(store.count_args.max_new == -1, "No limit must reach the store")
    assert(store.cards_args.order == 2, "Review order must reach the store")
    assert(store.count_args.day_start == store.cards_args.day_start,
        "The day-start value must reach both queries")
    local expected_start = require("lexiread/schedule").startOfDay(os.time(), 4)
    assert(math.abs(store.count_args.day_start - expected_start) < 2,
        "A 4 AM setting must resolve to 4 AM, not the option index")
    session.list:onMenuSelect(session.list.item_table[1])
    local grade = shown.buttons_table[2][1]
    assert(grade.text == "Good", "Interval labels must be hideable")
end

do
    local plugin, store = fixture({ card("first", 1), card("second", 0) }, { undo_depth = 2 })
    local session = Review.show(plugin)
    session.list:onMenuSelect(session.list.item_table[2])
    clock = clock + 1
    shown.buttons_table[2][1].callback()
    session.list:onMenuSelect(session.list.item_table[1])
    clock = clock + 1
    shown.buttons_table[2][1].callback()
    assert(session.undo_stack and #session.undo_stack == 2, "Undo must keep the configured depth")
    session:undo()
    assert(#session.undo_stack == 1, "Undo must pop one entry")
end

do
    local plugin, store = fixture({ card("first") }, { new_per_day = 0 })
    local session = Review.show(plugin)
    assert(shown.item_table[1].text == "New words are off", "Zero new cards must be explicit")
end

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("Review tests passed")
