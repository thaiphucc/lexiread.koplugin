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

local function showFirstMatch(ui)
    local results = ui.document:findAllText("\\b" .. WORD .. "\\b", true, 0, 5, true, 0x00FF)
    local match = assert(results and results[1], "Word is missing from the real book: " .. WORD)
    ui.rolling:onGotoXPointer(match.start)
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()
    local boxes = ui.document:getScreenBoxesFromPositions(match.start, match["end"], true)
    return assert(boxes[1], "The real-book word has no visible selection box")
end

local function renderedFor(overlay, want_hint)
    assert(not overlay.failed, "Word Wise paint failed; see the KOReader log")
    local key = WORD:lower()
    for item_index, item in ipairs(overlay.rendered or {}) do
        if item.word.key == key and (not want_hint or item.hint_box) then return item end
    end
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

    plugin:changeSetting("lookup_threshold", 1)
    plugin:changeSetting("overlay_enabled", 1)
    plugin:changeSetting("overlay_hints", 1)
    plugin:changeSetting("overlay_underline", 1)
    plugin:changeSetting("hint_position", 1)
    plugin:changeSetting("hint_dictionary", DICTIONARY)
    assert(plugin:hintDictionary() == DICTIONARY, "Enable this StarDict dictionary: " .. DICTIONARY)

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
    popup:onClose()
    ui.highlight:clear()
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()

    local mark = assert(renderedFor(overlay, false), "Real-book word has no Word Wise mark")
    local hint = renderedFor(overlay, true)
    screenshot("01-real-book-word-wise")
    local count = store:getWord(WORD).lookup_count
    local target = hint and center(hint.hint_box) or center(mark.word.boxes[1])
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
    profile:onClose()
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
