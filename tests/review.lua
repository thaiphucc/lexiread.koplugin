local saved = {}
for _, name in ipairs({ "ui/widget/textviewer", "ui/uimanager", "ui/time", "lexiread/review" }) do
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
    for _, row in ipairs(widget.buttons_table or {}) do
        for _, option in ipairs(row) do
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
    return {
        database = function() return store end,
        hintDictionary = function() return source end,
        notify = function(_, text, timeout) notices[#notices + 1] = { text = text, timeout = timeout } end,
        run = function(_, action) return action() end,
    }, notices
end

do
    local calls = 0
    local store = {
        dueCards = function()
            calls = calls + 1
            return calls == 1 and { card(1), card(2) } or {}
        end,
        cardCount = function() return 2 end,
        gradeCard = function() return true end,
    }
    local plugin, notices = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.title == "Review · 1 of 2", UI.shown.title)
    assert(UI.shown.text == "conundrum", UI.shown.text)
    local reveal = button(UI.shown, "Show meaning")
    assert(reveal, "Review must offer a meaning reveal")
    reveal.callback()
    assert(UI.shown.title == "Review · 1 of 2", UI.shown.title)
    assert(UI.shown.text:find("^A difficult question", 1), UI.shown.text)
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
    local reveal_second = button(UI.shown, "Show meaning")
    assert(reveal_second, "The second card must still reveal")
    reveal_second.callback()
    clock = clock + 1
    local grade_second = button(UI.shown, "Good")
    assert(grade_second, "The second card must still grade")
    grade_second.callback()
    assert(#notices == 1 and notices[1].text:find("Review complete", 1, true), notices[1] and notices[1].text)
    assert(notices[1].timeout == 3)
end

do
    local store = { dueCards = function() return {} end, cardCount = function() return 0 end }
    local plugin, notices = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.title == "Review")
    assert(UI.shown.text:find("No cards yet", 1, true), UI.shown.text)
    assert(UI.shown.text:find("dictionary", 1, true), UI.shown.text)
    assert(#notices == 0, "Opening an empty review must not use a transient notice")
end

do
    local store = { dueCards = function() return {} end, cardCount = function() return 3 end }
    local plugin = pluginFor(store, "en-en")
    Review.show(plugin)
    assert(UI.shown.text:find("No cards are due", 1, true), UI.shown.text)
end

do
    local store = { dueCards = function() return {} end, cardCount = function() return 0 end }
    local plugin = pluginFor(store, nil)
    Review.show(plugin)
    assert(UI.shown.text:find("dictionary", 1, true), UI.shown.text)
end

for name, module in pairs(saved) do package.loaded[name] = module end
print("Review tests passed")
