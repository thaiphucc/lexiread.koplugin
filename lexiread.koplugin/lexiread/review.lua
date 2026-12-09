local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local time = require("ui/time")
local _ = require("gettext")
local N_ = _.ngettext

local FSRS = require("lexiread/fsrs")
local Schedule = require("lexiread/schedule")
local Review = {}
Review.GRADE_GUARD = 0.35

local function backButton(session)
    return {
        text = _("Back to LexiRead"),
        callback = function()
            local plugin = session.plugin
            session:close()
            if plugin.showLexiReadMenu then plugin:showLexiReadMenu() end
        end,
    }
end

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

local function answerFor(card, definition, source)
    local sections = { definition ~= "" and definition or _("No definition saved.") }
    if card.excerpt and card.excerpt ~= "" then
        sections[#sections + 1] = _("Reading context") .. "\n" .. card.excerpt
    end
    if source and source ~= "" then
        sections[#sections + 1] = T(_("Dictionary: %1"), source)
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
    local waiting = self.store:newCardsWaiting(os.time())
    if self.store:cardCount() == 0 then
        if self.plugin:hintDictionary() or (self.plugin.reviewDictionary and self.plugin:reviewDictionary()) then
            text = _("No cards yet.\n\nWords enter Review after you look them up several times and a dictionary definition is saved.")
        else
            text = _("No cards yet.\n\nChoose an English to English dictionary under Word Wise, then look up a word a few times.")
        end
    elseif waiting > 0 then
        text = T(N_("Daily new-card limit reached.\n\n%1 new card is waiting. Reviews already scheduled will still appear when due.",
            "Daily new-card limit reached.\n\n%1 new cards are waiting. Reviews already scheduled will still appear when due.", waiting), waiting)
    else
        text = _("No cards are due.\n\nCome back when the next card is scheduled.")
    end
    self.complete = false
    self.revealed = false
    local buttons = {}
    local viewer
    local undo = self:undoButton()
    if undo then buttons[#buttons + 1] = { undo } end
    buttons[#buttons + 1] = { backButton(self) }
    buttons[#buttons + 1] = {{ text = _("Close"), callback = function() self:finish() end }}
    viewer = TextViewer:new{
        title = _("Review"),
        text = text,
        buttons_table = buttons,
        close_callback = function()
            if self.viewer == viewer then self:finish() end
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
    elseif self.store:newCardsWaiting(os.time()) > 0 then
        self:showEmpty()
    elseif self.graded > 0 then
        self:showComplete()
    else
        self:showEmpty()
    end
end

function Session:showComplete()
    self.complete = true
    local viewer
    local buttons = {}
    local undo = self:undoButton()
    if undo then buttons[#buttons + 1] = { undo } end
    buttons[#buttons + 1] = { backButton(self) }
    buttons[#buttons + 1] = {{
        text = _("Close"),
        callback = function() self:finish() end,
    }}
    viewer = TextViewer:new{
        title = _("Review complete"),
        text = T(N_("%1 card reviewed.", "%1 cards reviewed.", self.graded), self.graded),
        buttons_table = buttons,
        close_callback = function()
            if self.viewer == viewer then self:finish() end
        end,
    }
    self:close()
    self.viewer = viewer
    UIManager:show(viewer)
end

function Session:undoButton()
    local last = self.last_grade
    if not last then return nil end
    return {
        text = T(_("Undo last grade · %1"), ratings[last.rating]),
        callback = function() self:undo() end,
    }
end

function Session:undo()
    local last = self.last_grade
    if not last then return end
    self.plugin:run(function()
        local restored = self.store:undoGrade(last.card, last.previous)
        if not restored then
            self.plugin:notify(_("Could not undo this grade. Reopen Review to refresh the queue."), 3)
            return
        end
        self.cards = last.cards
        self.position = last.position
        self.graded = last.graded
        self.last_grade = nil
        self:showCard(true)
    end, true)
end

function Session:revalidate()
    local kept = {}
    local current, now = self.cards[self.position], os.time()
    for card_index, card in ipairs(self.cards) do
        if card_index < self.position then
            kept[#kept + 1] = card
        else
            local fresh = self.store:reviewCard(card.key)
            if fresh and fresh.dictionary == card.dictionary and fresh.due_at <= now then
                kept[#kept + 1] = fresh
            end
        end
    end
    self.cards = kept
    local next_card = kept[self.position]
    if not current or not next_card or current.key ~= next_card.key or current.reviews ~= next_card.reviews then
        self.revealed = false
    end
    return next_card ~= nil
end

function Session:grade(card, rating)
    if self.grade_after and time.now() < self.grade_after then return end
    self.grade_after = nil
    local now = os.time()
    local previous = {
        due_at = card.due_at, stability = card.stability, difficulty = card.difficulty,
        last_review = card.last_review, reviews = card.reviews,
    }
    local cards_before, position_before, graded_before = self.cards, self.position, self.graded
    local saved = self.store:gradeCard(card, rating, now, FSRS.schedule(card, rating, now))
    self:close()
    if saved then
        self.last_grade = {
            card = card, previous = previous, cards = cards_before, position = position_before,
            graded = graded_before, rating = rating,
        }
        self.graded = graded_before + 1
        self:nextCard()
        return
    end
    -- The word was marked Known/Hidden (or its card changed) while Review was
    -- open. Refresh the queue instead of leaving an unrecoverable card.
    self.last_grade = nil
    if self:revalidate() then
        self:showCard(false)
    else
        self:nextCard()
    end
end

function Session:showCard(revealed)
    local card = self.cards[self.position]
    self.complete = false
    self.revealed = revealed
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
    local undo = self:undoButton()
    if undo then buttons[#buttons + 1] = { undo } end
    buttons[#buttons + 1] = { backButton(self) }
    buttons[#buttons + 1] = {{ text = _("Close"), callback = function() self:finish() end }}

    self.grade_after = revealed and time.now() + Review.GRADE_GUARD or nil
    local answer
    if revealed then
        local preferred = self.plugin.reviewDictionary and self.plugin:reviewDictionary()
        local fallback = self.plugin.defaultReviewDictionary and self.plugin:defaultReviewDictionary()
        local definition, source = self.store:reviewEntry(card.key, preferred, fallback or card.dictionary)
        answer = answerFor(card, definition or card.definition, source or card.dictionary)
    end
    viewer = TextViewer:new{
        title = T(_("Review · %1 of %2"), self.position, #self.cards),
        text = answer or card.label,
        buttons_table = buttons,
        close_callback = function()
            if self.viewer == viewer then self:finish() end
        end,
    }
    self:close()
    self.viewer = viewer
    UIManager:show(viewer)
end

function Review.show(plugin)
    local existing = plugin.review_session
    if existing and existing.active then
        existing.plugin = plugin
        existing.store = plugin:database()
        existing:resume()
        return existing
    end
    local session = setmetatable({
        plugin = plugin, store = plugin:database(), cards = {}, position = 0, graded = 0,
        active = true, complete = false,
    }, Session)
    plugin.review_session = session
    session:nextCard()
    return session
end

function Session:resume()
    if not self.active then return end
    if self.complete then
        self:showComplete()
    elseif self:revalidate() then
        self:showCard(self.revealed == true)
    else
        self:nextCard()
    end
end

function Session:finish()
    self.active = false
    if self.plugin.review_session == self then self.plugin.review_session = nil end
    self:close()
end

return Review
