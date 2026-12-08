local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local time = require("ui/time")
local _ = require("gettext")

local FSRS = require("lexiread/fsrs")
local Schedule = require("lexiread/schedule")
local Review = {}
Review.GRADE_GUARD = 0.35
local Session = {}
Session.__index = Session

local PAGE_SIZE = 50
local DAY = 24 * 60 * 60
local ratings = { _("Again"), _("Hard"), _("Good"), _("Easy") }

local function intervalLabel(card, rating, now)
    local ok, schedule = pcall(FSRS.schedule, card, rating, now)
    if not ok or type(schedule.due_at) ~= "number" then return end
    local delay = math.max(0, schedule.due_at - now)
    if delay < DAY then
        return T(_("%1m"), math.max(1, math.floor(delay / 60 + 0.5)))
    end
    return T(_("%1d"), math.max(1, math.floor(delay / DAY + 0.5)))
end

local function answerFor(card)
    local sections = { card.definition ~= "" and card.definition or _("No definition saved.") }
    if card.dictionary and card.dictionary ~= "" then
        sections[#sections + 1] = T(_("From %1"), card.dictionary)
    end
    if card.excerpt and card.excerpt ~= "" then
        sections[#sections + 1] = _("Reading context") .. "\n" .. card.excerpt
    end
    return table.concat(sections, "\n\n")
end

function Session:close()
    local viewer = self.viewer
    self.viewer = nil
    if viewer then UIManager:close(viewer) end
end

function Session:showEmpty()
    local text
    if not self.plugin:hintDictionary() then
        text = _("No cards yet.\n\nChoose an English–English dictionary under Word Wise, then look up a word a few times.")
    elseif self.store:cardCount() == 0 then
        text = _("No cards yet.\n\nWords enter Review after you look them up several times and a dictionary definition is saved.")
    else
        text = _("No cards are due.\n\nCome back when the next card is scheduled.")
    end
    local viewer
    viewer = TextViewer:new{
        title = _("Review"),
        text = text,
        buttons_table = {{ { text = _("Close"), callback = function() UIManager:close(viewer) end } }},
        close_callback = function()
            if self.viewer == viewer then self.viewer = nil end
        end,
    }
    self:close()
    self.viewer = viewer
    UIManager:show(viewer)
end

function Session:nextCard()
    self.position = self.position + 1
    if self.position > #self.cards then
        local now = os.time()
        self.cards = self.store:dueCards(now, Schedule.startOfDay(now), Schedule.NEW_PER_DAY, PAGE_SIZE)
        self.position = 1
    end
    if self.cards[self.position] then
        self:showCard(false)
    elseif self.graded > 0 then
        self.plugin:notify(T(_("Review complete — %1 cards."), self.graded), 3)
    else
        self:showEmpty()
    end
end

function Session:grade(card, rating)
    if self.grade_after and time.now() < self.grade_after then return end
    self.grade_after = nil
    local now = os.time()
    local saved = self.store:gradeCard(card, rating, now, FSRS.schedule(card, rating, now))
    self:close()
    if saved then
        self.graded = self.graded + 1
        self:nextCard()
    else
        self.plugin:notify(_("This card changed. Reopen Review to refresh the queue."), 3)
    end
end

function Session:showCard(revealed)
    local card = self.cards[self.position]
    local viewer
    local function button(label, action)
        return {
            text = label,
            callback = function()
                if self.viewer == viewer then self.plugin:run(action, true) end
            end,
        }
    end
    local buttons
    if revealed then
        local now = os.time()
        local function gradeButton(rating)
            local interval = intervalLabel(card, rating, now)
            local label = interval and T(_("%1 · %2"), ratings[rating], interval) or ratings[rating]
            return button(label, function() self:grade(card, rating) end)
        end
        buttons = { { gradeButton(1), gradeButton(2) }, { gradeButton(3), gradeButton(4) } }
    else
        buttons = { { button(_("Show meaning"), function() self:showCard(true) end) } }
    end

    self.grade_after = revealed and time.now() + Review.GRADE_GUARD or nil
    viewer = TextViewer:new{
        title = T(_("Review · %1 of %2"), self.position, #self.cards),
        text = revealed and answerFor(card) or card.label,
        buttons_table = buttons,
        close_callback = function()
            if self.viewer == viewer then self.viewer = nil end
        end,
    }
    self:close()
    self.viewer = viewer
    UIManager:show(viewer)
end

function Review.show(plugin)
    local session = setmetatable({
        plugin = plugin, store = plugin:database(), cards = {}, position = 0, graded = 0,
    }, Session)
    session:nextCard()
end

return Review
