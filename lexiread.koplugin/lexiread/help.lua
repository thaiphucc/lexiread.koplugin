local _ = require("gettext")

local Help = {}

function Help.text(title, body)
    if not body or body == "" then return title end
    return title .. "\n\n" .. body
end

function Help.show(title, body)
    local InfoMessage = require("ui/widget/infomessage")
    local UIManager = require("ui/uimanager")
    UIManager:show(InfoMessage:new{ text = Help.text(title, body) })
end

-- Native TouchMenu long-press help. Disabled rows show help_text too.
function Help.attach(item, title, body)
    item.help_text = Help.text(title, body)
    item.help_title = title
    item.help_body = body
    return item
end

-- Classic Menu has no help_text. Show help on long-press and keep the row's
-- existing hold action reachable as an explicit button.
function Help.showItem(item)
    if not item then return true end
    local title = item.help_title or item.text or _("LexiRead")
    local body = item.help_body
    if not item.hold_callback then
        Help.show(title, body)
        return true
    end
    local ButtonDialog = require("ui/widget/buttondialog")
    local UIManager = require("ui/uimanager")
    local dialog
    dialog = ButtonDialog:new{
        title = Help.text(title, body),
        buttons = {
            {{
                text = item.hold_label or _("Open"),
                callback = function()
                    UIManager:close(dialog)
                    item.hold_callback()
                end,
            }},
            {{
                text = _("Close"),
                callback = function() UIManager:close(dialog) end,
            }},
        },
    }
    item.help_dialog = dialog
    UIManager:show(dialog)
    return true
end

function Help.onMenuHold(item)
    return Help.showItem(item)
end

return Help