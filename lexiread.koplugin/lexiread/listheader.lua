local ButtonTable = require("ui/widget/buttontable")
local TitleBar = require("ui/widget/titlebar")
local VerticalGroup = require("ui/widget/verticalgroup")

local ListHeader = VerticalGroup:extend{}

function ListHeader:init()
    self[1] = TitleBar:new(self.title_options)
    if self.actions and #self.actions > 0 then
        self[2] = ButtonTable:new{
            width = self.title_options.width,
            buttons = { self.actions },
        }
    end
end

function ListHeader:getHeight()
    return self:getSize().h
end

function ListHeader:setTitle(...)
    self[1]:setTitle(...)
    self:resetLayout()
end

function ListHeader:setSubTitle(...)
    self[1]:setSubTitle(...)
    self:resetLayout()
end

function ListHeader:generateVerticalLayout()
    local layout = self[1]:generateVerticalLayout()
    -- ButtonTable only exposes a focus layout on D-pad devices. Touch-only
    -- readers still render the buttons; they simply have no keyboard focus
    -- rows to merge into the Menu.
    local button_layout = self[2] and (self[2].layout or self[2].buttons_layout)
    for _, row in ipairs(button_layout or {}) do layout[#layout + 1] = row end
    return layout
end

return ListHeader
