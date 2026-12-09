local Device = require("device")
local Menu = require("ui/widget/menu")
local TouchMenu = require("ui/widget/touchmenu")
local UIManager = require("ui/uimanager")
local _ = require("gettext")

local Hub = {}

function Hub.close()
    if Hub.current then Hub.current:onClose() end
end

-- Back from a LexiRead screen reopens the same native submenu contents.
function Hub.show(plugin)
    Hub.close()
    local items = plugin:lexireadHubItems()
    items.icon = "appbar.settings"
    local widget
    local function close()
        if Hub.current == widget then Hub.current = nil end
        UIManager:close(widget)
    end
    if Device:isTouchDevice() or Device:hasDPad() then
        widget = TouchMenu:new{
            width = Device.screen:getWidth(), tab_item_table = { items }, last_index = 1,
            close_callback = close,
        }
    else
        widget = Menu:new{
            title = _("LexiRead"), item_table = Menu.itemTableFromTouchMenu({ items }),
            close_callback = close,
        }
    end
    Hub.current = widget
    UIManager:show(widget)
    return widget
end

return Hub
