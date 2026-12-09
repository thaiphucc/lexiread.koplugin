local Menu = require("ui/widget/menu")
local Screen = require("device").screen
local T = require("ffi/util").template
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local time = require("ui/time")
local _ = require("gettext")
local N_ = _.ngettext

local FSRS = require("lexiread/fsrs")
local Help = require("lexiread/help")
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

local DEFAULTS = {
    new_per_day = Schedule.NEW_PER_DAY, day_start = 0, order = 1, session_size = 0,
    dictionary = "", show_context = 1, show_dictionary = 1, show_hint = 0,
    card_mode = 1, retention = 0.90, max_interval = 36500, again_seconds = 600,
    undo_depth = 1, show_intervals = 1,
}

local function settingsFor(plugin)
    local configured = plugin.reviewSettings and plugin:reviewSettings() or {}
    local settings = {}
    for key, default in pairs(DEFAULTS) do
        local value = configured[key]
        settings[key] = value == nil and default or value
    end
    return settings
end

local function intervalLabel(card, rating, now, options)
    local schedule = FSRS.schedule(card, rating, now, options)
    local delay = math.max(0, schedule.due_at - now)
    if delay < DAY then
        return T(_("%1m"), math.max(1, math.floor(delay / 60 + 0.5)))
    end
    return T(_("%1d"), math.max(1, math.floor(delay / DAY + 0.5)))
end

local function answerFor(card, definition, source, settings)
    local sections = {}
    if settings.show_hint == 1 and card.hint and card.hint ~= ""
        and card.hint ~= definition then
        sections[#sections + 1] = "<p><strong>" .. RichText.escape(card.hint) .. "</strong></p>"
    end
    sections[#sections + 1] = "<p>" .. RichText.paragraph(
        definition ~= "" and definition or _("No definition saved.")) .. "</p>"
    if settings.show_context == 1 and card.excerpt and card.excerpt ~= "" then
        sections[#sections + 1] = RichText.heading(_("Reading context"))
        sections[#sections + 1] = RichText.context(card.excerpt)
    end
    if settings.show_dictionary == 1 and source and source ~= "" then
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
    if self.settings.session_size > 0 and self.graded >= self.settings.session_size then
        return _("Review session complete"),
            T(N_("%1 word reviewed.", "%1 words reviewed.", self.graded), self.graded)
    end
    if self.settings.new_per_day == 0 then
        return _("New words are off"),
            _("Turn on New words per day in Review settings to add new words.")
    end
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
    local settings = self.settings
    local start = Schedule.startOfDay(now, settings.day_start)
    local total = self.store:dueCount(now, start, settings.new_per_day)
    if settings.session_size > 0 then
        total = math.min(total, settings.session_size)
    end
    if self.offset >= total then
        self.offset = math.max(0, math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE)
    end
    local page_limit = math.max(0, math.min(PAGE_SIZE, total - self.offset))
    local cards = self.store:dueCards(now, start, settings.new_per_day,
        page_limit, self.offset, settings.order)
    local items = {}
    if #cards == 0 or (settings.session_size > 0 and self.graded >= settings.session_size) then
        local headline, detail = self:emptyRows(self.store:newCardsWaiting(now))
        items[1] = {
            text = headline, bold = true, select_enabled = false,
            help_title = headline, help_body = detail,
        }
        items[2] = {
            text = detail, dim = true, select_enabled = false,
            help_title = headline, help_body = detail,
        }
    else
        if self.offset > 0 then
            items[#items + 1] = { text = _("Previous group"), callback = function()
                self.offset = math.max(0, self.offset - PAGE_SIZE)
                self:showList()
            end }
        end
        for card_index, card in ipairs(cards) do
            items[#items + 1] = {
                text = card.label, bold = true,
                mandatory = card.reviews == 0 and _("New ›") or _("Due ›"),
                help_title = card.label,
                help_body = _("Tap to see the answer and grade this word. Long-press for this help."),
                callback = function()
                    self.revealed = false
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
        onMenuHold = function(_, item) return Help.onMenuHold(item) end,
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
        self.graded = math.max(0, self.graded - 1)
        table.remove(self.undo_stack)
        self.last_grade = self.undo_stack[#self.undo_stack]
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
    local schedule = FSRS.schedule(card, rating, now, {
        retention = self.settings.retention,
        max_interval = self.settings.max_interval,
        again_seconds = self.settings.again_seconds,
    })
    if self.store:gradeCard(card, rating, now, schedule) then
        self.graded = self.graded + 1
        if self.settings.undo_depth > 0 then
            local entry = { card = card, rating = rating, previous = previous, offset = self.offset }
            self.undo_stack[#self.undo_stack + 1] = entry
            while #self.undo_stack > self.settings.undo_depth do table.remove(self.undo_stack, 1) end
            self.last_grade = entry
        end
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
    local settings = self.settings
    local preferred = self.plugin.reviewDictionary and self.plugin:reviewDictionary()
    local fallback = self.plugin.defaultReviewDictionary and self.plugin:defaultReviewDictionary()
    local definition, source, hint = self.store:reviewEntry(key, preferred, fallback or card.dictionary)
    card.hint = hint
    local viewer
    local function gradeButton(rating)
        local label = ratings[rating]
        if settings.show_intervals == 1 then
            label = T(_("%1 · %2"), label, intervalLabel(card, rating, now, {
                retention = settings.retention,
                max_interval = settings.max_interval,
                again_seconds = settings.again_seconds,
            }))
        end
        return {
            text = label,
            font_bold = false,
            callback = function()
                if self.viewer == viewer then
                    self.plugin:run(function() self:grade(card, rating) end, true)
                end
            end,
        }
    end
    local answer = answerFor(card, definition or card.definition or "", source or card.dictionary, settings)
    local buttons
    if settings.card_mode == 2 and not self.revealed then
        buttons = {
            { { text = _("Show answer"), font_bold = false, callback = function()
                self.revealed = true
                self:closeDetail()
                self:showCard(key)
            end } },
            { { text = _("Back to Review"), font_bold = false, callback = function() self:closeDetail() end } },
        }
    else
        buttons = {
            { gradeButton(1), gradeButton(2) },
            { gradeButton(3), gradeButton(4) },
            { { text = _("Back to Review"), font_bold = false, callback = function() self:closeDetail() end } },
        }
    end
    viewer = TextViewer:new{
        title = card.label, title_shrink_font_to_fit = true, text_format = "html", show_menu = false,
        text = settings.card_mode == 2 and not self.revealed
            and RichText.document("<p>" .. RichText.paragraph(_("Recall the meaning, then show the answer.")) .. "</p>")
            or answer,
        buttons_table = buttons,
        close_callback = function()
            if self.viewer == viewer then self.viewer = nil end
            self:finish()
        end,
    }
    self.viewer = viewer
    if settings.card_mode ~= 2 or self.revealed then
        self.grade_after = time.now() + Review.GRADE_GUARD
    end
    UIManager:show(viewer)
end

function Review.show(plugin)
    local session = plugin.review_session
    if not session then
        session = setmetatable({
            plugin = plugin, offset = 0, graded = 0, undo_stack = {},
        }, Session)
        plugin.review_session = session
    end
    session.store = plugin:database()
    session.settings = settingsFor(plugin)
    session.revealed = false
    session:showList()
    return session
end

return Review