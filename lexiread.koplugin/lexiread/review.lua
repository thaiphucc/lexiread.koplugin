local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local _ = require("gettext")

local FSRS = require("lexiread/fsrs")
local Review = {}
local Session = {}
Session.__index = Session

local NEW_PER_DAY = 20
local PAGE_SIZE = 50
local ratings = { _("Again"), _("Hard"), _("Good"), _("Easy") }

local function startOfDay(now)
    local calendar = os.date("*t", now)
    calendar.hour, calendar.min, calendar.sec, calendar.isdst = 0, 0, 0, nil
    return os.time(calendar)
end

local function answerFor(card)
    local sections = { card.label, card.definition ~= "" and card.definition or _("No definition saved.") }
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

function Session:nextCard()
    self.position = self.position + 1
    if self.position > #self.cards then
        local now = os.time()
        self.cards = self.store:dueCards(now, startOfDay(now), NEW_PER_DAY, PAGE_SIZE)
        self.position = 1
    end
    if self.cards[self.position] then
        self:showCard(false)
    else
        self.plugin:notify(_("No cards are due for review."))
    end
end

function Session:grade(card, rating)
    local now = os.time()
    local saved = self.store:gradeCard(card, rating, now, FSRS.schedule(card, rating, now))
    self:close()
    if saved then
        self:nextCard()
    else
        self.plugin:notify(_("This card changed. Open vocabulary review to refresh the queue."))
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
        local function gradeButton(rating)
            return button(ratings[rating], function() self:grade(card, rating) end)
        end
        buttons = { { gradeButton(1), gradeButton(2) }, { gradeButton(3), gradeButton(4) } }
    else
        buttons = { { button(_("Reveal answer"), function() self:showCard(true) end) } }
    end

    -- Use the plain-text path of the native scrollable viewer.
    -- https://github.com/koreader/koreader/blob/v2026.07.1/frontend/ui/widget/textviewer.lua
    viewer = TextViewer:new{
        title = _("Vocabulary review"),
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
    local session = setmetatable({ plugin = plugin, store = plugin:database(), cards = {}, position = 0 }, Session)
    session:nextCard()
end

return Review
