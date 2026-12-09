local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local time = require("ui/time")
local _ = require("gettext")
local N_ = _.ngettext

local FSRS = require("lexiread/fsrs")
local ListChrome = require("lexiread/listchrome")
local ListHeader = require("lexiread/listheader")
local RichText = require("lexiread/richtext")
local Schedule = require("lexiread/schedule")

local Review = { GRADE_GUARD = 0.35 }
local Session = {}
Session.__index = Session

local PAGE_SIZE = 50
local DAY = 24 * 60 * 60
local ratings = { _("Again"), _("Hard"), _("Good"), _("Easy") }

local function intervalLabel(card, rating, now)
    local schedule = FSRS.schedule(card, rating, now)
    local delay = math.max(0, schedule.due_at - now)
    if delay < DAY then
        return T(_("%1m"), math.max(1, math.floor(delay / 60 + 0.5)))
    end
    return T(_("%1d"), math.max(1, math.floor(delay / DAY + 0.5)))
end

local function answerFor(card, definition, source)
    local sections = { "<p>" .. RichText.paragraph(
        definition ~= "" and definition or _("No definition saved.")) .. "</p>" }
    if card.excerpt and card.excerpt ~= "" then
        sections[#sections + 1] = RichText.heading(_("Reading context"))
        sections[#sections + 1] = RichText.context(card.excerpt)
    end
    if source and source ~= "" then
        sections[#sections + 1] = RichText.meta(T(_("Dictionary: %1"), source))
    end
    return RichText.document(table.concat(sections))
end

function Session:closeDetail()
    local viewer = self.viewer
    self.viewer = nil
    if viewer then UIManager:close(viewer) end
end

function Session:close()
    self:closeDetail()
    local list = self.list
    self.list = nil
    if list then UIManager:close(list) end
end

function Session:finish()
    self.plugin.review_session = nil
    self:close()
end

function Session:emptyRows(waiting)
    if waiting > 0 then
        return _("Daily new-card limit reached"),
            T(N_("%1 new word is waiting.", "%1 new words are waiting.", waiting), waiting)
    elseif self.store:cardCount() == 0 then
        local source = self.plugin.reviewDictionary and self.plugin:reviewDictionary() or self.plugin:hintDictionary()
        return _("No words to review yet"), source
            and _("Look up words while reading to add them here.")
            or _("Choose an English dictionary in Word Wise.")
    elseif self.graded > 0 then
        return _("Review complete"), T(N_("%1 word reviewed.", "%1 words reviewed.", self.graded), self.graded)
    end
    return _("No words are due"), _("Come back when your next review is scheduled.")
end

function Session:showList()
    self:close()
    local now = os.time()
    local start = Schedule.startOfDay(now)
    local total = self.store:dueCount(now, start, Schedule.NEW_PER_DAY)
    if self.offset >= total then
        self.offset = math.max(0, math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE)
    end
    local cards = self.store:dueCards(now, start, Schedule.NEW_PER_DAY, PAGE_SIZE, self.offset)
    local items = {}
    if #cards == 0 then
        local headline, detail = self:emptyRows(self.store:newCardsWaiting(now))
        items[1] = { text = headline, bold = true, select_enabled = false }
        items[2] = { text = detail, dim = true, select_enabled = false }
    else
        if self.offset > 0 then
            items[#items + 1] = { text = _("Previous group"), callback = function()
                self.offset = self.offset - PAGE_SIZE
                self:showList()
            end }
        end
        for card_index, card in ipairs(cards) do
            items[#items + 1] = {
                text = card.label, bold = true,
                mandatory = card.reviews == 0 and _("New ›") or _("Due ›"),
                callback = function()
                    self.plugin:run(function() self:showCard(card.key) end, true)
                end,
            }
        end
        if self.offset + #cards < total then
            items[#items + 1] = { text = _("Next group"), callback = function()
                self.offset = self.offset + PAGE_SIZE
                self:showList()
            end }
        end
    end
    local undo = self.last_grade and {
        text = T(_("Undo last grade · %1"), ratings[self.last_grade.rating]),
        callback = function() self.plugin:run(function() self:undo() end, true) end,
    }
    local width = Screen:getWidth()
    self.list = Menu:new{
        title = _("Review"), width = width, height = Screen:getHeight(),
        is_popout = false, is_borderless = true, is_enable_shortcut = false,
        item_table = items,
        onLeftButtonTap = function()
            self:close()
            if self.plugin.showLexiReadMenu then self.plugin:showLexiReadMenu() end
        end,
        -- Menu:onMenuSelect calls close_callback after leaf rows too. The
        -- real close event is the only place that ends the session.
        onCloseWidget = function(list)
            Menu.onCloseWidget(list)
            if self.list ~= list then return end
            self.list = nil
            self:finish()
        end,
        custom_title_bar = ListHeader:new{
            title_options = {
                width = width, fullscreen = true, title = _("Review"), with_bottom_line = true,
                subtitle = total > 0 and T(N_("%1 word due", "%1 words due", total), total) or nil,
                left_icon = "chevron.left", left_icon_tap_callback = function()
                    self:close()
                    if self.plugin.showLexiReadMenu then self.plugin:showLexiReadMenu() end
                end,
                close_callback = function()
                    self:finish()
                end,
            },
            actions = undo and { undo } or nil,
        },
    }
    ListChrome.hideSinglePagePager(self.list)
    UIManager:show(self.list)
end

function Session:undo()
    local last = self.last_grade
    if not last then return end
    if self.store:undoGrade(last.card, last.previous) then
        self.graded = self.graded - 1
        self.last_grade = nil
        self.offset = last.offset
        self:showList()
    else
        self.plugin:notify(_("Could not undo this grade. Reopen Review to refresh the list."), 4)
    end
end

function Session:grade(card, rating)
    if time.now() < self.grade_after then return end
    local now = os.time()
    local previous = {
        due_at = card.due_at, stability = card.stability, difficulty = card.difficulty,
        last_review = card.last_review, reviews = card.reviews,
    }
    if self.store:gradeCard(card, rating, now, FSRS.schedule(card, rating, now)) then
        self.graded = self.graded + 1
        self.last_grade = { card = card, rating = rating, previous = previous, offset = self.offset }
    else
        self.plugin:notify(_("This word is no longer due. The list has been refreshed."), 4)
    end
    self:showList()
end

function Session:showCard(key)
    local card = self.store:reviewCard(key)
    local now = os.time()
    if not card or card.due_at > now then
        self:showList()
        self.plugin:notify(_("This word is no longer due. The list has been refreshed."), 4)
        return
    end
    local preferred = self.plugin.reviewDictionary and self.plugin:reviewDictionary()
    local fallback = self.plugin.defaultReviewDictionary and self.plugin:defaultReviewDictionary()
    local definition, source = self.store:reviewEntry(key, preferred, fallback or card.dictionary)
    local viewer
    local function gradeButton(rating)
        return {
            text = T(_("%1 · %2"), ratings[rating], intervalLabel(card, rating, now)),
            font_bold = false,
            callback = function()
                if self.viewer == viewer then
                    self.plugin:run(function() self:grade(card, rating) end, true)
                end
            end,
        }
    end
    viewer = TextViewer:new{
        title = card.label, title_shrink_font_to_fit = true, text_format = "html", show_menu = false,
        text = answerFor(card, definition or card.definition or "", source or card.dictionary),
        buttons_table = {
            { gradeButton(1), gradeButton(2) },
            { gradeButton(3), gradeButton(4) },
            { { text = _("Back to Review"), font_bold = false, callback = function() self:closeDetail() end } },
        },
        close_callback = function()
            if self.viewer == viewer then self.viewer = nil end
            self:finish()
        end,
    }
    self.viewer = viewer
    self.grade_after = time.now() + Review.GRADE_GUARD
    UIManager:show(viewer)
end

function Review.show(plugin)
    local session = plugin.review_session
    if not session then
        session = setmetatable({ plugin = plugin, offset = 0, graded = 0 }, Session)
        plugin.review_session = session
    end
    session.store = plugin:database()
    session:showList()
    return session
end

return Review
