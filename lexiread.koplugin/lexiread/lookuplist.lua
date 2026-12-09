local Blitbuffer = require("ffi/blitbuffer")
local ButtonTable = require("ui/widget/buttontable")
local FocusManager = require("ui/widget/focusmanager")
local Font = require("ui/font")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local GestureRange = require("ui/gesturerange")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local HorizontalSpan = require("ui/widget/horizontalspan")
local InputContainer = require("ui/widget/container/inputcontainer")
local LineWidget = require("ui/widget/linewidget")
local Screen = require("device").screen
local TextBoxWidget = require("ui/widget/textboxwidget")
local TextWidget = require("ui/widget/textwidget")
local TitleBar = require("ui/widget/titlebar")
local T = require("ffi/util").template
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")

local Context = require("lexiread/context")

local LookupList = FocusManager:extend{ covers_fullscreen = true }
local LookupRow = InputContainer:extend{}

function LookupRow:init()
    local padding = Screen:scaleBySize(14)
    local width = self.width - 2 * padding
    local text = Context.sentence(self.event.excerpt, self.event.label or self.word)
    local stamp = self.event.looked_up_at
    -- @translators Short date and time on a lookup list row.
    local date = os.date(_("%d %b %Y, %H:%M"), stamp)
    local time = TextWidget:new{
        text = date, face = Font:getFace("smallinfofont", 15),
        fgcolor = Blitbuffer.Color8(0x60),
        max_width = math.floor(width * 0.4),
    }
    local title_width = width - time:getSize().w - padding
    local title = TextWidget:new{
        text = self.headline, face = Font:getFace("smallinfofontbold", 20), max_width = title_width,
    }
    local face = Font:getFace("NotoSerif-Regular.ttf", 17)
    local function makePreview(visible_text)
        return TextBoxWidget:new{
            text = visible_text, face = face, width = width,
            fgcolor = text ~= "" and Blitbuffer.COLOR_BLACK or Blitbuffer.COLOR_DARK_GRAY,
        }
    end
    local visible_text = text ~= "" and Context.preview(text, function(candidate)
        local widget = makePreview(candidate)
        local fits = widget:getSize().h <= Screen:scaleBySize(52) and not widget.has_split_inside_word
        widget:free()
        return fits
    end) or _("No reading context saved")
    local preview = makePreview(visible_text)
    local top = HorizontalGroup:new{
        align = "center",
        title,
        HorizontalSpan:new{ width = width - title:getSize().w - time:getSize().w },
        time,
    }
    self.frame = FrameContainer:new{
        bordersize = 1,
        color = Blitbuffer.COLOR_WHITE,
        padding = 0,
        padding_left = padding - 1,
        padding_right = padding - 1,
        padding_top = Screen:scaleBySize(7),
        VerticalGroup:new{
            align = "left",
            top,
            VerticalSpan:new{ width = Screen:scaleBySize(4) },
            preview,
            VerticalSpan:new{ width = math.max(0, self.height - top:getSize().h - preview:getSize().h
                - Screen:scaleBySize(11) - 3) },
            LineWidget:new{
                dimen = Geom:new{ w = width, h = 1 }, background = Blitbuffer.COLOR_LIGHT_GRAY,
            },
        },
    }
    self[1] = self.frame
    self.dimen = self.frame:getSize()
    self.ges_events = {
        LookupTap = { GestureRange:new{ ges = "tap", range = self.dimen } },
        LookupHold = { GestureRange:new{ ges = "hold", range = self.dimen } },
    }
end

function LookupRow:onLookupTap()
    self.callback()
    return true
end

function LookupRow:onLookupHold()
    self.hold_callback()
    return true
end

function LookupRow:onFocus()
    self.frame.color = Blitbuffer.COLOR_BLACK
    UIManager:setDirty(self.show_parent, "ui", self.dimen)
end

function LookupRow:onUnfocus()
    self.frame.color = Blitbuffer.COLOR_WHITE
    UIManager:setDirty(self.show_parent, "ui", self.dimen)
end

function LookupList:onClose()
    UIManager:close(self)
    return true
end

function LookupList:onCloseWidget()
    UIManager:setDirty(nil, "ui", self.dimen)
    self:free()
end

function LookupList:init()
    self.key_events.Close = { { "Back" } }
    self.key_events.Previous = { { "LPgBack" }, { "RPgBack" } }
    self.key_events.Next = { { "LPgFwd" }, { "RPgFwd" } }
    self:showPage(1)
end

function LookupList:onPrevious()
    self:showPage(self.page - 1)
    return true
end

function LookupList:onNext()
    self:showPage(self.page + 1)
    return true
end

function LookupList:showPage(page)
    local width, height = Screen:getWidth(), Screen:getHeight()
    local header = TitleBar:new{
        width = width, title = self.title, subtitle = self.subtitle,
        fullscreen = true, with_bottom_line = true,
        left_icon = "chevron.left", left_icon_tap_callback = function() self:onClose() end,
        close_callback = function() self:onClose() end,
        show_parent = self,
    }
    local row_height = Screen:scaleBySize(96)
    local limit = math.max(1, math.floor((height - header:getHeight() - Screen:scaleBySize(60)) / row_height))
    local pages = math.max(1, math.ceil(self.total / limit))
    page = math.max(1, math.min(page, pages))
    if page == self.page then header:free(); return end
    if self[1] then self[1]:free() end
    self.page, self.pages = page, pages
    self.events = self.fetch((page - 1) * limit, limit)
    self.rows = {}
    self.layout = header:generateVerticalLayout()
    local content = VerticalGroup:new{ align = "left", header }
    for _, event in ipairs(self.events) do
        local row = LookupRow:new{
            event = event, headline = self.headline(event), word = self.word,
            width = width, height = row_height, show_parent = self,
            callback = function() self.activate(event, self) end,
            hold_callback = function() self.preview(event) end,
        }
        self.rows[#self.rows + 1] = row
        self.layout[#self.layout + 1] = { row }
        content[#content + 1] = row
    end
    if #self.rows == 0 then
        content[#content + 1] = FrameContainer:new{
            bordersize = 0,
            TextWidget:new{ text = _("No lookups recorded."), face = Font:getFace("smallinfofont", 18) },
        }
    end
    if pages > 1 then
        local pager = ButtonTable:new{
            width = width, show_parent = self,
            buttons = { {
                { text = _("Newer"), enabled = page > 1, callback = function() self:onPrevious() end },
                { text = T(_("%1 of %2"), page, pages), enabled = false },
                { text = _("Earlier"), enabled = page < pages, callback = function() self:onNext() end },
            } },
        }
        local spare = height - content:getSize().h - pager:getSize().h
        content[#content + 1] = VerticalSpan:new{ width = math.max(0, spare) }
        content[#content + 1] = pager
        content:resetLayout()
        for _, row in ipairs(pager.layout or {}) do self.layout[#self.layout + 1] = row end
    end
    self.dimen = Geom:new{ x = 0, y = 0, w = width, h = height }
    self[1] = FrameContainer:new{
        width = width, height = height, bordersize = 0, padding = 0,
        background = Blitbuffer.COLOR_WHITE, content,
    }
    self.selected = { x = 1, y = 1 }
    self:refocusWidget()
    UIManager:setDirty(self, "ui", self.dimen)
end

return LookupList
