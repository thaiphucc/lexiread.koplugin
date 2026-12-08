local ButtonDialog = require("ui/widget/buttondialog")
local UIManager = require("ui/uimanager")
local _ = require("gettext")

-- One canonical LexiRead home. Every feature returns here through the same
-- widget, so Back/Close do not depend on KOReader's current menu tab.
local Hub = {}
Hub.current = nil

function Hub.close()
    local widget = Hub.current
    Hub.current = nil
    if widget then UIManager:close(widget) end
end

local function label(item)
    if item.text_func then
        local ok, text = pcall(item.text_func)
        if ok and type(text) == "string" and text ~= "" then return text end
    end
    return item.text or ""
end

local function enabled(item)
    if item.enabled == false then return false end
    if item.enabled_func then
        local ok, value = pcall(item.enabled_func)
        if ok and value == false then return false end
    end
    return true
end

function Hub.showItems(plugin, title, items, back, back_text)
    Hub.close()
    local buttons = {}
    local function children_of(entry)
        return entry.sub_item_table_func and entry.sub_item_table_func() or entry.sub_item_table
    end
    local function reopen()
        Hub.showItems(plugin, title, items, back, back_text)
    end
    local function addItem(item)
        local sub = children_of(item)
        local text = label(item)
        local child_items = sub
        if item.checked_func then
            local ok, checked = pcall(item.checked_func)
            if ok and checked then text = text .. " · " .. _("On") end
        end
        local is_enabled = enabled(item)
        buttons[#buttons + 1] = {{
            text = text,
            enabled = is_enabled,
            callback = function()
                if not is_enabled then
                    if item.disabled_text then plugin:notify(item.disabled_text, 3) end
                    return
                end
                if child_items then
                    Hub.showItems(plugin, text, child_items, function()
                        Hub.showItems(plugin, title, items, back, back_text)
                    end, _("Back"))
                elseif item.callback then
                    if item.keep_open then
                        -- Settings stay open and refresh their labels.
                        plugin:run(item.callback, true)
                        reopen()
                    else
                        Hub.close()
                        plugin:run(item.callback, true)
                    end
                end
            end,
        }}
    end
    for item_index, item in ipairs(items or {}) do addItem(item) end
    buttons[#buttons + 1] = {{
        text = back and (back_text or _("Back")) or _("Close"),
        callback = function()
            if back then back() else Hub.close() end
        end,
    }}
    local dialog
    dialog = ButtonDialog:new{
        title = title,
        buttons = buttons,
        tap_close_callback = function()
            if Hub.current == dialog then Hub.current = nil end
        end,
    }
    Hub.current = dialog
    UIManager:show(dialog)
    return dialog
end

function Hub.show(plugin)
    return Hub.showItems(plugin, _("LexiRead"), plugin:lexireadHubItems(), nil)
end

return Hub
