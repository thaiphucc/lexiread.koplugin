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
        if not page or page < 1 or page == math.huge then
            return nil, _("The saved reading position is invalid.")
        end
        return { kind = "page", page = page, book_path = event.book_path }
    end
    if locator:match("^page:") then return nil, _("The saved reading position is invalid.") end
    return { kind = "xpointer", locator = locator, book_path = event.book_path }
end

local function moveTo(ui, target)
    local unsupported = _("This book cannot navigate to the saved position.")
    if target.kind == "page" then
        local navigator = ui.paging or ui.rolling
        if not navigator or type(navigator.onGotoPage) ~= "function" then return nil, unsupported end
        local ok, count = pcall(ui.document.getPageCount, ui.document)
        if not ok then
            logger.warn("LexiRead could not read the page count:", count)
            return nil, unsupported
        end
        if type(count) ~= "number" or target.page > count then
            return nil, _("The saved page is outside this book.")
        end
        return function() return navigator:onGotoPage(target.page) end
    end
    if not ui.rolling or type(ui.rolling.onGotoXPointer) ~= "function" then
        return nil, unsupported
    end
    local document = ui.document
    local ok, valid
    if document.isXPointerInDocument then
        ok, valid = pcall(document.isXPointerInDocument, document, target.locator)
    else
        local page
        ok, page = pcall(document.getPageFromXPointer, document, target.locator)
        if ok then valid = type(page) == "number" and page >= 1 else valid = page end
    end
    if not ok then logger.warn("LexiRead could not check the saved reading position:", valid) end
    if not ok or not valid then return nil, _("The saved reading position is no longer valid.") end
    return function() return ui.rolling:onGotoXPointer(target.locator) end
end

local function navigate(action)
    local ok, result = pcall(action)
    if ok and result ~= false then return true end
    if not ok then logger.warn("LexiRead could not jump to saved reading position:", result) end
    return false, _("The reader could not open the saved position.")
end

local function prepare(ui, event)
    local target, reason = Jump.resolve(event)
    if not target then return nil, reason end
    if not ui or not ui.document then
        return nil, _("Open a book before returning to a lookup.")
    end
    if ui.document.file == target.book_path then
        local action, detail = moveTo(ui, target)
        if not action then return nil, detail end
        return target, action
    end
    if lfs.attributes(target.book_path, "mode") ~= "file" then
        return nil, _("The book is no longer at its saved location.")
    end
    if type(ui.switchDocument) ~= "function" then return nil, _("The reader cannot switch books here.") end
    local DocumentRegistry = require("document/documentregistry")
    if not DocumentRegistry:hasProvider(target.book_path) then
        return nil, _("The reader does not support this book.")
    end
    return target
end

function Jump.canOpen(plugin, event)
    local target, result = prepare(plugin and plugin.ui, event)
    if not target then return false, result end
    return true
end

function Jump.to(plugin, event, close)
    local ui = plugin and plugin.ui
    local target, action = prepare(ui, event)
    local function fail(reason)
        if plugin and plugin.notify then plugin:notify(reason, 3) end
        return false
    end
    if not target then return fail(action) end
    if action then
        local ok, reason = navigate(action)
        if not ok then return fail(reason) end
        if close then close() end
        return true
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
            return fail(_("The book opened, but LexiRead could not find its position."))
        end
        local move, reason = moveTo(new_ui, target)
        if not move then return fail(reason) end
        local ok, detail = navigate(move)
        if not ok then return fail(detail) end
    end

    local ok, accepted = pcall(ui.switchDocument, ui, target.book_path, true, afterOpen)
    if not ok or accepted == false then
        if not ok then logger.warn("LexiRead could not switch books:", accepted) end
        return fail(_("LexiRead could not open this book."))
    end
    if close then close() end
    return true
end

return Jump
