-- Real-book native probe. Enable with LEXIREAD_REAL_BOOK_PROBE=1 and pass
-- LEXIREAD_REAL_BOOK_WORD. The book is opened by reader.lua; the profile must
-- contain the en-en StarDict and this patch. Screenshots go to
-- LEXIREAD_NATIVE_SCREENSHOTS when set.
if os.getenv("LEXIREAD_REAL_BOOK_PROBE") ~= "1" then return end

local Device = require("device")
local Event = require("ui/event")
local Geom = require("ui/geometry")
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")
local WORD = assert(os.getenv("LEXIREAD_REAL_BOOK_WORD"), "Set LEXIREAD_REAL_BOOK_WORD")
assert(WORD:match("^[a-z]+$"), "Use a lowercase English word for the real-book probe")
local DICTIONARY = os.getenv("LEXIREAD_NATIVE_PROBE_DICT") or "en-en"
local screenshot_dir = os.getenv("LEXIREAD_NATIVE_SCREENSHOTS")

if not G_reader_settings:has("color_rendering") then
    G_reader_settings:saveSetting("color_rendering", Device:hasColorScreen())
end

local function screenshot(name)
    if not screenshot_dir or screenshot_dir == "" then return end
    local path = screenshot_dir .. "/" .. name .. ".png"
    UIManager:forceRePaint()
    Device.screen:shot(path)
    local file = assert(io.open(path, "rb"))
    local header = file:read(8)
    file:close()
    assert(header == "\137PNG\r\n\26\n", "Could not capture screenshot: " .. path)
end

local function waitFor(description, seconds, check, diagnose)
    for _ = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    if diagnose then logger.err("LEXIREAD REAL BOOK TIMEOUT", diagnose()) end
    error("Timed out waiting for " .. description)
end

local function center(box)
    return Geom:new{ x = box.x + math.floor(box.w / 2), y = box.y + math.floor(box.h / 2) }
end

local function visibleWidget()
    local top = UIManager:getTopmostVisibleWidget()
    if not top then return "none" end
    return tostring(top.name or top.lookupword or top.title or top.text or top)
end

local function popupFor(ui, previous)
    return waitFor("dictionary popup for " .. WORD, 8, function()
        local popup = ui.dictionary.dict_window
        if popup and popup ~= previous and UIManager:getTopmostVisibleWidget() == popup then
            local found
            for result_index, result in ipairs(popup.results) do
                if result.dict == DICTIONARY and not result.no_result
                    and type(result.definition) == "string" and result.definition ~= "" then
                    found = true
                    break
                end
            end
            assert(found, "No StarDict result from " .. DICTIONARY)
            return popup
        end
    end, visibleWidget)
end

local function showWord(ui, word, min_page)
    local results = ui.document:findAllText(word, true, 0, 20, false, 0x00FF)
    local match
    for _, candidate in ipairs(results or {}) do
        local page = ui.document:getPageFromXPointer(candidate.start)
        if page and page >= (min_page or 0)
            and page <= (tonumber(os.getenv("LEXIREAD_REAL_BOOK_MAX_PAGE")) or 150) then
            match = candidate
            break
        end
    end
    match = assert(match, "Word is missing from the real book: " .. word)
    ui.rolling:onGotoXPointer(match.start)
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()
    local boxes = ui.document:getScreenBoxesFromPositions(match.start, match["end"], true)
    return assert(boxes[1], "The real-book word has no visible selection box")
end

local function showFirstMatch(ui)
    return showWord(ui, WORD)
end

local function renderedFor(overlay, want_hint)
    assert(not overlay.failed, "Word Wise paint failed; see the KOReader log")
    local key = WORD:lower()
    for item_index, item in ipairs(overlay.rendered or {}) do
        if item.word.key == key and (not want_hint or item.hint_box) then return item end
    end
end

local function findMenuItem(items, id)
    for _, item in ipairs(items or {}) do
        local text = item.text
        if not text and item.text_func then text = item.text_func() end
        if item.id == id or text == id then return item end
        local found = findMenuItem(item.sub_item_table, id)
        if found then return found end
    end
end

local function closeToReader(ui)
    for _ = 1, 6 do
        local top = UIManager:getTopmostVisibleWidget()
        if not top or top == ui then break end
        pcall(function() UIManager:close(top) end)
        UIManager:forceRePaint()
    end
end

local function openLexiReadMenu(ui)
    ui.menu:onShowMenu()
    local menu = waitFor("native reader menu", 5, function()
        return ui.menu.menu_container and ui.menu.menu_container[1]
    end, visibleWidget)
    local target = ui.menu.menu_items and ui.menu.menu_items.lexiread
    assert(target, "LexiRead menu item missing")
    local function findPath(items)
        for _, item in ipairs(items or {}) do
            if item == target or item.id == "lexiread" then return { item } end
            local path = findPath(item.sub_item_table)
            if path then table.insert(path, 1, item); return path end
        end
    end
    local path, tab
    for index, items in ipairs(menu.tab_item_table or {}) do
        path = findPath(items)
        if path then tab = index; break end
    end
    assert(tab, "LexiRead is not reachable in the native menu")
    menu.bar:switchToTab(tab)
    menu:switchMenuTab(tab)
    for _, item in ipairs(path) do menu:onMenuSelect(item) end
    UIManager:forceRePaint()
    return menu
end

local function closeNativeMenu(ui)
    if ui.menu and ui.menu.menu_container then
        pcall(function() UIManager:close(ui.menu.menu_container) end)
        ui.menu.menu_container = nil
    end
    closeToReader(ui)
end

local function buttonByText(widget, label)
    for _, row in ipairs(widget.buttons_table or {}) do
        for _, button in ipairs(row) do
            if button.text == label or (type(button.text) == "string"
                and button.text:find(label, 1, true)) then
                return button
            end
        end
    end
end

local function captureShowcase(ui, plugin, overlay, store)
    closeToReader(ui)
    plugin:changeSetting("auto_hints", 1)
    plugin:changeSetting("auto_hint_density", 2)
    require("lexiread/bookstats").show(plugin)
    waitFor("This book", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.title == "This book" then return top end
    end, visibleWidget)
    screenshot("05-real-this-book")
    closeToReader(ui)

    require("lexiread/library").show(plugin)
    waitFor("My words", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.title == "My words" then return top end
    end, visibleWidget)
    screenshot("06-real-library")
    closeToReader(ui)

    plugin:createCards(WORD)
    local Review = require("lexiread/review")
    local session = Review.show(plugin)
    assert(session and session.list, "Review list did not open")
    screenshot("07-real-review")
    local row = findMenuItem(session.list.item_table or session.list.items, WORD)
    if row then
        session.list:onMenuSelect(row)
        assert(session.viewer, "Review answer did not open")
        screenshot("08-real-review-answer")
        local good = assert(buttonByText(session.viewer, "Good"), "Review Good button missing")
        good.callback()
        waitFor("review list after grading", 5, function()
            return UIManager:getTopmostVisibleWidget() == session.list
        end, visibleWidget)
        assert(session.list.custom_title_bar.actions[1], "Undo missing after grading")
        screenshot("08-real-review-undo")
        session.list.custom_title_bar.actions[1].callback()
        coroutine.yield(0.2)
        UIManager:forceRePaint()
    end
    session:finish()
    closeToReader(ui)

    local menu = openLexiReadMenu(ui)
    local wordwise = assert(findMenuItem(menu.item_table, "wordwise"), "Word Wise submenu missing")
    menu:onMenuSelect(wordwise)
    assert(findMenuItem(menu.item_table, "Automatic hints"), "Automatic hints settings missing")
    coroutine.yield(0.2)
    UIManager:forceRePaint()
    screenshot("09-real-word-wise-settings")
    menu:backToUpperMenu()
    local about = assert(findMenuItem(menu.item_table, "about"), "About submenu missing")
    menu:onMenuSelect(about)
    coroutine.yield(0.2)
    UIManager:forceRePaint()
    screenshot("10-real-about-updates")
    closeNativeMenu(ui)
    logger.info("LEXIREAD REAL BOOK CHECK", "showcase surfaces")
end

local function captureHistory(profile, word)
    local history = buttonByText(profile, "Lookup history")
    if not history then return profile end
    history.callback()
    local timeline = waitFor("lookup history", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= profile and type(top.title) == "string"
            and top.title:find("Lookups for", 1, true) then return top end
    end, visibleWidget)
    screenshot("04-real-history")
    assert(timeline.onClose, "Lookup history Back action missing")
    timeline:onClose()
    return waitFor("word profile after history", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.text_format == "html" and top.title == word then return top end
    end, visibleWidget)
end

local function run()
    local ui = waitFor("unobstructed EPUB ReaderUI", 20, function()
        local instance = ReaderUI.instance
        if instance and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end, visibleWidget)
    assert(ui.document.file:match("%.epub$"), "Open a real EPUB")
    assert(ui.view.view_mode == "page", "The real book must open in page mode")
    local plugin = assert(ui.lexiread, "ReaderUI did not load LexiRead")
    local overlay = assert(plugin.overlay, "LexiRead did not register the EPUB overlay")
    local store = plugin:database()
    if os.getenv("LEXIREAD_REAL_BOOK_SHOWCASE") == "1" then
        ui.font:onSetFontSize(24)
        ui.font:onSetLineSpace(175)
        coroutine.yield(0.5)
    end

    if os.getenv("LEXIREAD_REAL_BOOK_AUTO_ONLY") == "1" then
        local auto_word = assert(os.getenv("LEXIREAD_REAL_BOOK_AUTO_WORD"))
        plugin:changeSetting("auto_hints", 1)
        plugin:changeSetting("auto_hint_density", tonumber(os.getenv("LEXIREAD_REAL_BOOK_AUTO_DENSITY")) or 3)
        showWord(ui, auto_word, 10)
        local target_rendered
        for _, item in ipairs(overlay.rendered or {}) do
            if item.auto and item.hint_box then
                if item.word.key == auto_word then target_rendered = true end
            end
        end
        assert(target_rendered, "The target automatic hint is not on this page: " .. auto_word)
        assert(store:getWord(auto_word) == nil)
        screenshot("01-real-auto-hint")
        logger.info("LEXIREAD REAL BOOK PASS", "auto-only", auto_word)
        return
    end
    plugin:changeSetting("lookup_threshold", 1)
    plugin:changeSetting("overlay_enabled", 1)
    plugin:changeSetting("overlay_hints", 1)
    plugin:changeSetting("overlay_underline", 1)
    plugin:changeSetting("hint_position", tonumber(os.getenv("LEXIREAD_REAL_BOOK_HINT_POSITION")) or 1)
    local hint_source = os.getenv("LEXIREAD_REAL_BOOK_HINT_SOURCE") or DICTIONARY
    plugin:changeSetting("hint_dictionary", hint_source)
    assert(plugin:hintDictionary() == hint_source, "Enable this hint source: " .. hint_source)
    -- Keep the manual-hint screenshots clean. The automatic hint gets its own
    -- capture after the profile flow.
    plugin:changeSetting("auto_hints", 0)

    local pos = center(showFirstMatch(ui))
    pos.x, pos.y = pos.x + ui.view.state.offset.x, pos.y + ui.view.state.offset.y
    local previous = ui.dictionary.dict_window
    assert(ui.highlight:onHold(nil, { ges = "hold", pos = pos }), "The reader did not select the real-book word")
    assert(ui.highlight.selected_text
        and ui.dictionary:cleanSelection(ui.highlight.selected_text.text, false):lower() == WORD,
        "The reader selected a different word")
    ui.highlight:onHoldRelease()
    local popup = popupFor(ui, previous)
    local row = store:getWord(WORD)
    assert(row and row.lookup_count == 1, "Real-book lookup was not counted")
    assert(popup.word:lower() == WORD, "The popup lost its original lookup word")
    if WORD == "miles" and DICTIONARY == "en-en" then
        assert(popup.lookupword == "mile", "Expected StarDict to show the singular entry first")
    end
    assert(popup.button_table:getButtonById("lexiread_lookups"), "Word profile button missing for " .. WORD)
    assert(plugin:getPopupWord(popup).key == WORD, "The popup used the dictionary headword as the profile key")
    if os.getenv("LEXIREAD_REAL_BOOK_SHOWCASE") == "1" then
        screenshot("02-real-book-tapped")
        popup.button_table:getButtonById("lexiread_lookups"):onTapSelectButton()
        local profile = UIManager:getTopmostVisibleWidget()
        assert(profile and profile.title:lower() == WORD and profile.text_format == "html")
        screenshot("03-real-book-profile")
        profile = captureHistory(profile, WORD)
        profile:onClose()
        captureShowcase(ui, plugin, overlay, store)
        logger.info("LEXIREAD REAL BOOK CHECK", "showcase surfaces")
        return
    end
    popup:onClose()
    ui.highlight:clear()
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()

    local mark = assert(renderedFor(overlay, false), "Real-book word has no Word Wise mark")
    local hint = renderedFor(overlay, true)
    screenshot("01-real-book-word-wise")
    local count = store:getWord(WORD).lookup_count
    local target = hint and center(hint.hint_box) or center(mark.word.boxes[1])
    previous = ui.dictionary.dict_window
    UIManager:sendEvent(Event:new("Gesture", {
        ges = "tap", pos = target, time = UIManager:getTime(),
    }))
    local tapped = popupFor(ui, previous)
    assert(store:getWord(WORD).lookup_count == count + 1, "Real-book Word Wise tap was not counted")
    screenshot("02-real-book-tapped")
    local profile_button = assert(tapped.button_table:getButtonById("lexiread_lookups"))
    profile_button:onTapSelectButton()
    local profile = UIManager:getTopmostVisibleWidget()
    assert(profile and profile.title:lower() == WORD and profile.text_format == "html",
        "The dictionary did not open the profile for the selected word")
    screenshot("03-real-book-profile")
    if os.getenv("LEXIREAD_REAL_BOOK_SHOWCASE") == "1" then
        profile = captureHistory(profile, WORD)
    end
    profile:onClose()
    if os.getenv("LEXIREAD_REAL_BOOK_SHOWCASE") == "1" then
        captureShowcase(ui, plugin, overlay, store)
    end
    if WORD == "miles" then
        previous = ui.dictionary.dict_window
        ui.dictionary:onLookupWord(WORD, true)
        local known = assert(popupFor(ui, previous).button_table:getButtonById("lexiread_known"))
        known:onTapSelectButton()
        assert(store:getWord(WORD).status == "known" and not store:getWord("mile"),
            "Mark as known must update the original word only")
    end
    logger.info("LEXIREAD REAL BOOK CHECK", "mark, popup, tap", WORD, DICTIONARY)
    if not hint then logger.warn("LEXIREAD REAL BOOK", "hint dropped for space; mark and tap still verified") end
end

local probe = coroutine.create(run)
local function step()
    local ok, delay = coroutine.resume(probe)
    if not ok then
        logger.err("LEXIREAD REAL BOOK FAIL", debug.traceback(probe, tostring(delay)))
        pcall(screenshot, "00-failure")
        UIManager:quit(1)
    elseif coroutine.status(probe) == "dead" then
        logger.info("LEXIREAD REAL BOOK PASS", WORD, DICTIONARY)
        UIManager:quit(0)
    else
        UIManager:scheduleIn(delay, step)
    end
end

UIManager:scheduleIn(0.2, step)
