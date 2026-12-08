local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local _ = require("gettext")

local Jump = {}

function Jump.resolve(event)
    if type(event) ~= "table" then return nil, _("No saved reading position.") end
    if type(event.book_path) ~= "string" or event.book_path == "" then
        return nil, _("No book path was saved for this lookup.")
    end
    local locator = event.locator
    if type(locator) ~= "string" or locator == "" then
        return nil, _("No reading position was saved for this lookup.")
    end
    local page = locator:match("^page:(%d+)$")
    if page then
        page = tonumber(page)
        if not page or page < 1 then return nil, _("The saved reading position is invalid.") end
        return { kind = "page", page = page, book_path = event.book_path }
    end
    if locator:match("^page:") then return nil, _("The saved reading position is invalid.") end
    return { kind = "xpointer", locator = locator, book_path = event.book_path }
end

function Jump.inDocument(ui, event)
    if not ui or not ui.document then return false, _("This book cannot navigate to the saved position.") end
    local target, reason = Jump.resolve(event)
    if not target then return false, reason end
    if target.kind == "page" then
        local count = ui.document:getPageCount()
        if type(count) ~= "number" or target.page > count then
            return false, _("The saved page is outside this book.")
        end
        local navigator = ui.paging or ui.rolling
        if not navigator or type(navigator.onGotoPage) ~= "function" then
            return false, _("This book cannot navigate to the saved position.")
        end
        local ok = pcall(navigator.onGotoPage, navigator, target.page)
        return ok, ok and nil or _("The reader could not open the saved page.")
    end
    if not ui.rolling or type(ui.rolling.onGotoXPointer) ~= "function" then
        return false, _("This book cannot navigate to the saved position.")
    end
    local ok, page = pcall(ui.document.getPageFromXPointer, ui.document, target.locator)
    if not ok or type(page) ~= "number" or page < 1 then
        return false, _("The saved reading position is no longer valid.")
    end
    ok = pcall(ui.rolling.onGotoXPointer, ui.rolling, target.locator)
    return ok, ok and nil or _("The reader could not open the saved position.")
end

function Jump.to(plugin, event, close)
    local target, reason = Jump.resolve(event)
    if not target then
        if plugin and plugin.notify then plugin:notify(reason, 3) end
        return false
    end
    local ui = plugin and plugin.ui
    if not ui or not ui.document then
        if plugin and plugin.notify then plugin:notify(_("Open a book before returning to a lookup."), 3) end
        return false
    end
    if close then close() end

    if ui.document.file == target.book_path then
        local ok, detail = Jump.inDocument(ui, event)
        if not ok and plugin.notify then plugin:notify(detail, 3) end
        return ok
    end

    if lfs.attributes(target.book_path, "mode") ~= "file" then
        if plugin.notify then plugin:notify(_("The book is no longer at its saved location."), 3) end
        return false
    end

    local function afterOpen(opened_ui)
        -- ReaderUI invokes this callback from init, before assigning
        -- ReaderUI.instance. The callback's self is the new reader.
        local new_ui = opened_ui
        if not new_ui or not new_ui.document then
            local ReaderUI = require("apps/reader/readerui")
            new_ui = ReaderUI.instance
        end
        if not new_ui or not new_ui.document or new_ui.document.file ~= target.book_path then
            if plugin.notify then plugin:notify(_("The book opened, but LexiRead could not find its position."), 3) end
            return
        end
        local ok, detail = Jump.inDocument(new_ui, event)
        if not ok and plugin.notify then plugin:notify(detail, 3) end
    end

    local ok, err = pcall(ui.switchDocument, ui, target.book_path, true, afterOpen)
    if not ok then
        logger.warn("LexiRead jump:", err)
        if plugin.notify then plugin:notify(_("LexiRead could not open this book."), 3) end
        return false
    end
    return true
end

return Jump
