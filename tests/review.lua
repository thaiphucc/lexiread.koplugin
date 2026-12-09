local saved = {}
for name_index, name in ipairs({ "ui/widget/textviewer", "ui/uimanager", "ui/time", "lexiread/review" }) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local UI = { shown = nil, closed = 0 }
local clock = 100
package.loaded["ui/widget/textviewer"] = {
    new = function(_, opts) return opts end,
}
package.loaded["ui/uimanager"] = {
    show = function(_, widget) UI.shown = widget end,
    close = function(_, widget)
        UI.closed = UI.closed + 1
        if UI.shown == widget then UI.shown = nil end
    end,
}
package.loaded["ui/time"] = { now = function() return clock end }
local Review = require("lexiread/review")

local function button(widget, label)
    for row_index, row in ipairs(widget.buttons_table or {}) do
        for option_index, option in ipairs(row) do
            if option.text == label or (option.text or ""):find(label, 1, true) then return option end
        end
    end
end

local function card(index)
    return {
        key = "word" .. index, label = "conundrum",
        definition = "A difficult question or riddle.",
        dictionary = "en-en", excerpt = "Another reader understood the conundrum immediately.",
        due_at = 0, reviews = 0, stability = nil, difficulty = nil, last_review = nil,
    }
end

local function pluginFor(store, source)
    local notices = {}
    if not store.reviewEntry then store.reviewEntry = function() end end
    if not store.reviewCard then
        store.reviewCard = function(_, key)
            if rawget(store, "reject_review_cards") then return nil end
            local current = rawget(store, "current_card")
            if current then
                if current.key == key then return current end
                return nil
            end
            local index = tonumber(key:match("(%d+)$")) or 1
            local fallback = card(index)
            fallback.key = key
            return fallback
        end
    end
    local plugin = {
        database = function() return store end,
        hintDictionary = function() return source end,
        notify = function(_, text, timeout) notices[#notices + 1] = { text = text, timeout = timeout } end,
        run = function(_, action) return action() end,
    }
    return plugin, notices
end

do
    local item = card(1)
    local entry = "1. The first full definition.\n\n2. A second sense with an example."
    local store = {
        dueCards = function() return { item } end,
        reviewEntry = function(_, key, preferred, original)
            assert(key == item.key and preferred == "Preferred dictionary" and original == item.dictionary)
            return entry, preferred
        end,
    }
    local plugin = pluginFor(store, "lexiread-hints")
    plugin.reviewDictionary = function() return "Preferred dictionary" end
    Review.show(plugin)
    assert(button(UI.shown, "Show meaning")).callback()
    assert(UI.shown.text:find(entry, 1, true), "Review must present all saved senses from the preferred dictionary")
    assert(UI.shown.text:find("Dictionary: Preferred dictionary", 1, true))
    assert(item.dictionary == "en-en" and item.reviews == 0, "Revealing a different source must not mutate the card")
end

do
    local calls, graded, undone = 0, 0, 0
    local store = {
        dueCards = function()
            calls = calls + 1
            return calls == 1 and { card(1), card(2) } or {}
        end,
        cardCount = function() return 2 end,
        newCardsWaiting = function() return 0 end,
        gradeCard = function() graded = graded + 1; return true end,
        undoGrade = function() undone = undone + 1; return true end,
    }
    store.reviewCard = function(_, key)
        if key == "word1" then return card(1) end
        if key == "word2" then return card(2) end
    end
    local plugin, notices = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.title == "Review · 1 of 2", UI.shown.title)
    assert(UI.shown.text == "conundrum", UI.shown.text)
    local reveal = button(UI.shown, "Show meaning")
    assert(reveal, "Review must offer a meaning reveal")
    reveal.callback()
    assert(UI.shown.title == "Review · 1 of 2", UI.shown.title)
    assert(UI.shown.text:find("^A difficult question", 1), UI.shown.text)
    local context_at = assert(UI.shown.text:find("Reading context", 1, true), "Reading context missing")
    local source_at = assert(UI.shown.text:find("Dictionary:", 1, true), "Dictionary source missing")
    assert(context_at < source_at, "Reading context must come before dictionary metadata")
    assert(not button(UI.shown, "Undo last grade"), "Undo must not appear before a grade")
    local grade = button(UI.shown, "Good")
    assert(grade, "Review must offer grade buttons")
    assert(grade.text:find("Good", 1, true) and (grade.text:find("d", 1, true) or grade.text:find("m", 1, true)))
    local revealed_view = UI.shown
    grade.callback()
    assert(UI.shown == revealed_view, "An immediate tap after revealing must not grade")
    clock = clock + 1
    grade.callback()
    assert(#notices == 0, "Finishing one of two cards must not announce completion")
    assert(UI.shown.title == "Review · 2 of 2", UI.shown.title)
    local undo = assert(button(UI.shown, "Undo last grade"), "The next card must offer undo")
    undo.callback()
    assert(undone == 1, "Undo must reach the store")
    assert(UI.shown.title == "Review · 1 of 2", UI.shown.title)
    assert(UI.shown.text:find("^A difficult question", 1), "Undo must restore the graded answer")
    assert(not button(UI.shown, "Undo last grade"), "Undo must not be available twice")

    clock = clock + 1
    local regrade = assert(button(UI.shown, "Good"), "The restored card must be gradeable")
    regrade.callback()
    assert(UI.shown.title == "Review · 2 of 2", UI.shown.title)
    local reveal_second = button(UI.shown, "Show meaning")
    assert(reveal_second, "The second card must still reveal")
    reveal_second.callback()
    clock = clock + 1
    local grade_second = button(UI.shown, "Good")
    assert(grade_second, "The second card must still grade")
    grade_second.callback()
    assert(UI.shown.title == "Review complete", UI.shown.title)
    assert(UI.shown.text:find("2 cards", 1, true), UI.shown.text)
    local undo_complete = assert(button(UI.shown, "Undo last grade"), "Completion must offer undo")
    undo_complete.callback()
    assert(undone == 2, "Undo from completion must reach the store")
    assert(UI.shown.title == "Review · 2 of 2", UI.shown.title)
    assert(not button(UI.shown, "Undo last grade"), "Undo from completion must clear itself")
    assert(graded == 3, "The test should have graded three times")
    assert(#notices == 0, "Completion must not use a transient notice")
end

do
    local calls, graded = 0, 0
    local store = {
        dueCards = function()
            calls = calls + 1
            return calls == 1 and { card(1) } or {}
        end,
        cardCount = function() return 1 end,
        newCardsWaiting = function() return 4 end,
        gradeCard = function() graded = graded + 1; return true end,
        undoGrade = function() return true end,
    }
    store.reviewCard = function(_, key)
        if key == "word1" then return card(1) end
    end
    local plugin = pluginFor(store, "en-en")
    Review.show(plugin)
    local reveal = button(UI.shown, "Show meaning")
    reveal.callback()
    clock = clock + 1
    local grade = button(UI.shown, "Good")
    grade.callback()
    assert(graded == 1)
    assert(UI.shown.title == "Review", UI.shown.title)
    assert(UI.shown.text:find("Daily new-card limit", 1, true), UI.shown.text)
    assert(UI.shown.text:find("4 new cards", 1, true), UI.shown.text)
    local back = assert(button(UI.shown, "Back to LexiRead"))
    back.callback()
    Review.show(plugin)
    assert(UI.shown.text:find("Daily new-card limit", 1, true), "Back must preserve the daily-limit state")
    local undo = assert(button(UI.shown, "Undo last grade"), "The daily-limit state must allow Undo")
    undo.callback()
    assert(UI.shown.title == "Review · 1 of 1", UI.shown.title)
end

do
    local store = {
        dueCards = function() return {} end,
        cardCount = function() return 0 end,
        newCardsWaiting = function() return 0 end,
    }
    local plugin, notices = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.title == "Review")
    assert(UI.shown.text:find("No cards yet", 1, true), UI.shown.text)
    assert(UI.shown.text:find("dictionary", 1, true), UI.shown.text)
    assert(#notices == 0, "Opening an empty review must not use a transient notice")
end

do
    local store = {
        dueCards = function() return {} end,
        cardCount = function() return 3 end,
        newCardsWaiting = function() return 0 end,
    }
    local plugin, notices = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.text:find("No cards", 1, true), UI.shown.text)
    assert(#notices == 0)
end

do
    local store = {
        dueCards = function() return {} end,
        cardCount = function() return 3 end,
        newCardsWaiting = function() return 4 end,
    }
    local plugin = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.text:find("Daily new-card limit", 1, true), UI.shown.text)
    assert(UI.shown.text:find("4 new cards", 1, true), UI.shown.text)
    assert(not button(UI.shown, "Undo last grade"), "No undo before a grade")
end

do
    local store = {
        dueCards = function() return {} end,
        cardCount = function() return 0 end,
        newCardsWaiting = function() return 0 end,
    }
    local plugin = pluginFor(store, nil)
    Review.show(plugin)
    assert(UI.shown.text:find("dictionary", 1, true), UI.shown.text)
end

do
    local store = {
        dueCards = function() return {} end,
        cardCount = function() return 3 end,
        newCardsWaiting = function() return 0 end,
    }
    Review.show(pluginFor(store, nil))
    assert(UI.shown.text:find("No cards are due", 1, true), "Scheduled cards still exist without a selected source")
end

do
    local current = card(1)
    local store = {
        current_card = current,
        dueCards = function(self)
            if self.current_card then return { self.current_card } end
            return {}
        end,
        cardCount = function() return 1 end,
        newCardsWaiting = function() return 0 end,
        gradeCard = function() return false end,
    }
    local plugin, notices = pluginFor(store, "en-en")
    local menu_opened = 0
    plugin.showLexiReadMenu = function() menu_opened = menu_opened + 1 end
    local session = Review.show(plugin)
    assert(UI.shown.text == "conundrum")
    local back = assert(button(UI.shown, "Back to LexiRead"))
    back.callback()
    store.current_card = nil
    store.reject_review_cards = true -- the word was marked Known or Hidden
    assert(Review.show(plugin) == session, "The preserved session should resume")
    assert(UI.shown.title == "Review", "A stale card must be removed from the queue")
    assert(UI.shown.text:find("No cards", 1, true), UI.shown.text)
    assert(session.active, "Back still preserves a valid session")
    assert(menu_opened == 1)
end

do
    local first, second = card(1), card(2)
    second.label = "next question"
    local store = {
        dueCards = function() return { first, second } end,
        cardCount = function() return 2 end,
        newCardsWaiting = function() return 0 end,
        reviewCard = function(_, key)
            if key == second.key then return second end
        end,
    }
    local plugin = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(button(UI.shown, "Show meaning")).callback()
    assert(button(UI.shown, "Back to LexiRead")).callback()
    Review.show(plugin)
    assert(UI.shown.text == second.label, "A replacement card must start on the question")
    assert(button(UI.shown, "Show meaning"))
end

do
    local calls = 0
    local store = {
        dueCards = function()
            calls = calls + 1
            return calls == 1 and { card(1) } or {}
        end,
        cardCount = function() return 1 end,
        newCardsWaiting = function() return 0 end,
        gradeCard = function() return true end,
        undoGrade = function() return true end,
    }
    local plugin = pluginFor(store, "en-en")
    local menu_opened = 0
    plugin.showLexiReadMenu = function() menu_opened = menu_opened + 1 end
    local session = Review.show(plugin)
    local back = assert(button(UI.shown, "Back to LexiRead"), "Review must have Back to LexiRead")
    assert(session.active == true)
    back.callback()
    assert(UI.shown == nil, "Back must close the Review surface before opening the menu")
    assert(menu_opened == 1, "Back must open LexiRead")
    assert(plugin.review_session == session, "Back must keep the review session alive")
    assert(session.active, "Back must not end the review session")
    local resumed = Review.show(plugin)
    assert(resumed == session, "Reopening Review must resume the same session")
    assert(UI.shown.title == "Review · 1 of 1", UI.shown.title)
    local close = assert(button(UI.shown, "Close"), "Review must have Close")
    close.callback()
    assert(UI.shown == nil, "Close must close the Review surface")
    assert(plugin.review_session == nil, "Close must end the review session")

    local native = Review.show(plugin)
    assert(native.active)
    local native_close = UI.shown.close_callback
    assert(native_close, "Review must expose native dismissal handling")
    native_close()
    assert(UI.shown == nil, "Native dismissal must close the Review surface")
    assert(plugin.review_session == nil, "Native dismissal must end the review session")
    assert(not native.active)
    assert(native:resume() == nil, "A native-dismissed Review session must stay closed")
    assert(UI.shown == nil, "Resuming an inactive session must not recreate its viewer")
end

for name, module in pairs(saved) do package.loaded[name] = module end
print("Review tests passed")
