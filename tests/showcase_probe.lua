-- Capture the remaining plugin surfaces for the showcase PDF.
-- Modes: LEXIREAD_SHOWCASE=empty (fresh profile, no lookups), or populated.
if os.getenv("LEXIREAD_SHOWCASE") == nil then return end

local Device = require("device")
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")

local screenshot_dir = assert(os.getenv("LEXIREAD_NATIVE_SCREENSHOTS"))
local mode = os.getenv("LEXIREAD_SHOWCASE")

if not G_reader_settings:has("color_rendering") then
    G_reader_settings:saveSetting("color_rendering", Device:hasColorScreen())
end

local function screenshot(name)
    local path = screenshot_dir .. "/" .. name .. ".png"
    UIManager:forceRePaint()
    Device.screen:shot(path)
    local file = assert(io.open(path, "rb"))
    local header = file:read(8)
    file:close()
    assert(header == "\137PNG\r\n\26\n", "Could not capture " .. path)
end

local function waitFor(description, seconds, check)
    for _ = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    error("Timed out waiting for " .. description)
end

local function top()
    return UIManager:getTopmostVisibleWidget()
end

local function findMenu(items, label)
    for item_index, item in ipairs(items or {}) do
        local text = item.text
        if not text and item.text_func then text = item.text_func() end
        if text == label then return item end
        local found = findMenu(item.sub_item_table, label)
        if found then return found end
    end
end

local function closeTop()
    local widget = top()
    if widget then UIManager:close(widget) end
    UIManager:forceRePaint()
end

local function openMainMenu(ui)
    ui.menu:onShowMenu()
    local menu = waitFor("main menu", 5, function()
        local widget = ui.menu.menu_container and ui.menu.menu_container[1]
        if widget and widget.tab_item_table then return widget end
    end)
    local lexiread = ui.menu.menu_items and ui.menu.menu_items.lexiread
    assert(lexiread, "LexiRead menu missing")
    assert(lexiread.callback, "LexiRead must expose its canonical home action")
    lexiread.callback()
    UIManager:forceRePaint()
    return menu, lexiread
end

local function closeMainMenu(ui)
    ui.menu:onCloseReaderMenu()
    UIManager:forceRePaint()
end

local function libraryMenu(plugin)
    require("lexiread/library").show(plugin)
    return waitFor("My words", 5, function()
        local widget = top()
        if widget and widget.title == "My words" then return widget end
    end)
end

local function runEmpty(ui, plugin)
    openMainMenu(ui)
    local Hub = require("lexiread/hub")
    local hub = assert(Hub.current, "LexiRead home missing")
    assert(hub.title == "LexiRead", "LexiRead home title mismatch")
    screenshot("01-root-setup")
    local function hubButton(widget, label)
        for row_index, row in ipairs(widget.buttons or {}) do
            for button_index, button in ipairs(row) do
                if button.text == label or (type(button.text) == "string"
                    and button.text:find(label, 1, true) == 1) then return button end
            end
        end
    end
    local wordwise = assert(hubButton(hub, "Word Wise"), "Word Wise action missing")
    wordwise.callback()
    local wordwise_hub = assert(Hub.current, "Word Wise settings missing")
    assert(wordwise_hub.title == "Word Wise", "Word Wise title mismatch")
    assert(hubButton(wordwise_hub, "Definition dictionary"), "Definition dictionary missing")
    screenshot("02-word-wise-setup")
    local dictionary = assert(hubButton(wordwise_hub, "Definition dictionary"))
    dictionary.callback()
    local dictionary_hub = assert(Hub.current, "Definition dictionary hub missing")
    assert(type(dictionary_hub.title) == "string"
        and dictionary_hub.title:find("Definition dictionary", 1, true) == 1,
        "Definition dictionary title mismatch")
    UIManager:forceRePaint()
    screenshot("03-hint-dictionary")
    Hub.close()
    Hub.close()
    Hub.close()

    libraryMenu(plugin)
    screenshot("04-library-empty")
    closeTop()

    require("lexiread/bookstats").show(plugin)
    waitFor("This book", 5, function()
        local widget = top()
        if widget and widget.title == "This book" then return widget end
    end)
    screenshot("05-this-book-empty")
    closeTop()

    plugin:changeSetting("hint_dictionary", "")
    require("lexiread/review").show(plugin)
    waitFor("Review", 5, function()
        local widget = top()
        if widget and type(widget.title) == "string" and widget.title:find("^Review") then return widget end
    end)
    screenshot("06-review-no-dictionary")
    closeTop()

    plugin:changeSetting("hint_dictionary", "LexiRead Test English")
    require("lexiread/review").show(plugin)
    waitFor("Review without cards", 5, function()
        local widget = top()
        if widget and type(widget.title) == "string" and widget.title:find("^Review") then return widget end
    end)
    screenshot("07-review-no-cards")
    closeTop()
end

local function runPopulated(ui, plugin)
    local menu = libraryMenu(plugin)
    local search = assert(findMenu(menu.items or menu.item_table, "Search"), "Library search row missing")
    search.callback()
    local input = waitFor("library search", 5, function()
        local widget = top()
        if widget and widget.title == "Search my words" then return widget end
    end)
    screenshot("13-library-search")
    UIManager:close(input)
    UIManager:forceRePaint()

    local filter = assert(findMenu(menu.items or menu.item_table, "Filter"), "Library filter row missing")
    filter.callback()
    screenshot("14-library-filter")
    closeTop()

    local sort = assert(findMenu(menu.items or menu.item_table, "Sort"), "Library sort row missing")
    sort.callback()
    screenshot("15-library-sort")
    closeTop()

    search = assert(findMenu(menu.items or menu.item_table, "Search"), "Library search row missing")
    search.callback()
    input = waitFor("library search for no-match", 5, function()
        local widget = top()
        if widget and widget.title == "Search my words" then return widget end
    end)
    input:setInputText("zzzz")
    local search_button = assert(input.button_table:getButtonById("search"), "Search dialog has no search button")
    search_button.callback()
    waitFor("no-match library", 5, function()
        local widget = top()
        if widget and widget.title == "My words" and findMenu(widget.items or widget.item_table, "No words match this view.") then
            return widget
        end
    end)
    screenshot("16-library-no-match")
    local clear = assert(findMenu(top().items or top().item_table, "Clear search and filters"), "Clear action missing")
    clear.callback()
    UIManager:forceRePaint()
    closeTop()

    local db = plugin:database()
    local row = db:list("", "", "count", 1, 0)[1]
    if row then
        require("lexiread/library").showProfile(plugin, row.key)
        local profile = waitFor("word profile", 5, function()
            local widget = top()
            if widget and widget.title and widget.title:find(row.label, 1, true) then return widget end
        end)
        local hide = nil
        for _, button_row in ipairs(profile.buttons or {}) do
            for button_index, button in ipairs(button_row) do
                if button.text == "Hide this word" then hide = button end
            end
        end
        if hide then
            hide.callback()
            waitFor("hide confirmation", 5, function()
                local widget = top()
                if widget and widget.text and widget.text:find("Hide this word", 1, true) then return widget end
            end)
            screenshot("17-hide-confirm")
            closeTop()
        end
        closeTop()
    end
end

local function run()
    local ui = waitFor("unobstructed ReaderUI", 20, function()
        local instance = ReaderUI.instance
        if instance and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end)
    local plugin = assert(ui.lexiread, "LexiRead not loaded")
    plugin:changeSetting("overlay_enabled", 1)
    plugin:changeSetting("overlay_hints", 1)
    plugin:changeSetting("overlay_underline", 1)
    plugin:changeSetting("hint_position", 1)
    if mode == "empty" then
        runEmpty(ui, plugin)
    else
        runPopulated(ui, plugin)
    end
    logger.info("LEXIREAD SHOWCASE PASS", mode)
end

local probe = coroutine.create(run)
local function step()
    local ok, delay = coroutine.resume(probe)
    if not ok then
        logger.err("LEXIREAD SHOWCASE FAIL", debug.traceback(probe, tostring(delay)))
        pcall(screenshot, "00-failure")
        UIManager:quit(1)
    elseif coroutine.status(probe) == "dead" then
        UIManager:quit(0)
    else
        UIManager:scheduleIn(delay, step)
    end
end

UIManager:scheduleIn(0.2, step)
