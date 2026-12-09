-- Run this late user patch in a disposable KOReader profile. Copy it to
-- $KO_HOME/patches/2-lexiread-native-probe.lua, install LexiRead and the
-- generated StarDict fixture in that profile, then open the generated
-- first.epub with LEXIREAD_NATIVE_PROBE=1 in the environment. The probe
-- also opens the generated second.epub from the same directory.
-- Set LEXIREAD_NATIVE_PROBE_DICT to test another installed dictionary.
-- LEXIREAD_NATIVE_PROBE_DEFINITION optionally checks a substring in its result.
-- Set LEXIREAD_NATIVE_SCREENSHOTS to an existing directory to save PNGs.
-- The probe changes the isolated LexiRead settings and quits after one run.
if os.getenv("LEXIREAD_NATIVE_PROBE") ~= "1" then return end

local Device = require("device")
local Event = require("ui/event")
local Geom = require("ui/geometry")
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")
local _ = require("gettext")

local WORD = "conundrum"
local FIXTURE_DICT = "LexiRead Test English"
local dictionary_name = os.getenv("LEXIREAD_NATIVE_PROBE_DICT") or FIXTURE_DICT
local probe_bundled = dictionary_name == "lexiread-hints"
local popup_dictionary = probe_bundled and FIXTURE_DICT or dictionary_name
local expected_definition = not probe_bundled and (
    os.getenv("LEXIREAD_NATIVE_PROBE_DEFINITION")
    or (dictionary_name == FIXTURE_DICT and "A difficult problem.")
) or nil
local expected_hint = os.getenv("LEXIREAD_NATIVE_PROBE_HINT")
    or (probe_bundled and "confusing problem or puzzle")
local screenshot_dir = os.getenv("LEXIREAD_NATIVE_SCREENSHOTS")

-- Record the platform default before reader.lua can show its first-run color notice.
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
    for _i = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    if diagnose then logger.err("LEXIREAD NATIVE TIMEOUT", diagnose()) end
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
            assert(popup.lookupword == WORD or popup.word == WORD, "Unexpected dictionary lookup word")
            local found
            for result_index, result in ipairs(popup.results) do
                if result.dict == popup_dictionary and not result.no_result then
                    assert(type(result.definition) == "string" and result.definition ~= "", "Empty definition")
                    if expected_definition then
                        assert(result.definition:find(expected_definition, 1, true), "Unexpected fixture definition")
                    end
                    found = true
                    break
                end
            end
            assert(found, "No StarDict result from " .. popup_dictionary)
            return popup
        end
    end, function()
        local popup = ui.dictionary.dict_window
        local row = ui.lexiread:database():getWord(WORD)
        return string.format("top=%s, popup=%s, new=%s, recorded=%s",
            visibleWidget(), tostring(popup and (popup.lookupword or popup.word)),
            tostring(popup ~= previous), tostring(row and row.lookup_count))
    end)
end

local function markFor(overlay, want_hint)
    assert(not overlay.failed, "Word Wise paint failed. See the LexiRead overlay warning")
    for item_index, item in ipairs(overlay.rendered or {}) do
        if item.word.key == WORD and (not want_hint or item.hint_box) then return item end
    end
end

local function showFirstMatch(ui)
    local results = ui.document:findAllText(WORD, true, 0, 5, false, 0x00FF)
    local match = assert(results and results[1], "Word is missing from fixture")
    ui.rolling:onGotoXPointer(match.start)
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()
    local boxes = ui.document:getScreenBoxesFromPositions(match.start, match["end"], true)
    return assert(boxes[1], "Fixture word has no visible selection box")
end

local function profileButton(dialog, label)
    for row_index, row in ipairs(dialog.buttons or {}) do
        for button_index, button in ipairs(row) do
            if button.text == label then return button end
        end
    end
    error("Word profile button missing: " .. label)
end

local function buttonByText(widget, label)
    for row_index, row in ipairs(widget.buttons_table or {}) do
        for button_index, button in ipairs(row) do
            if button.text == label or (type(button.text) == "string"
                and button.text:find(label, 1, true)) then return button end
        end
    end
end

local function widgetTitled(title, description)
    return waitFor(description, 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.title == title then return top end
    end, visibleWidget)
end

local function dismissInfoMessage()
    local top = UIManager:getTopmostVisibleWidget()
    if top and type(top.text) == "string" and top.timeout then UIManager:close(top) end
end

local function run()
    local ui = waitFor("unobstructed EPUB ReaderUI", 20, function()
        local instance = ReaderUI.instance
        if instance and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end, visibleWidget)
    assert(ui.document.file:match("/first%.epub$"), "Open the generated first.epub in a disposable profile")
    local plugin = assert(ui.lexiread, "ReaderUI did not load LexiRead")
    local overlay = assert(plugin.overlay, "LexiRead did not register the EPUB overlay")
    local store = plugin:database()
    assert(not store:getWord(WORD), "Use a fresh test profile with no existing entry for " .. WORD)
    assert(plugin:setting("reopen_known", 1) == 1, "Automatic resumption should default to enabled")
    assert(ui.view.view_mode == "page", "Set the fixture reader to page mode")
    assert(ui.document:getVisiblePageCount() == 1, "Set the fixture reader to one visible page")

    plugin:changeSetting("lookup_threshold", 2)
    plugin:changeSetting("overlay_enabled", 1)
    plugin:changeSetting("overlay_underline", 1)
    plugin:changeSetting("overlay_hints", 1)
    plugin:changeSetting("hint_position", 1)
    plugin:changeSetting("hint_dictionary", dictionary_name)
    assert(plugin:hintDictionary() == dictionary_name, "Enable this hint source: " .. dictionary_name)

    local pos = center(showFirstMatch(ui))
    pos.x, pos.y = pos.x + ui.view.state.offset.x, pos.y + ui.view.state.offset.y
    G_reader_settings:saveSetting("highlight_action_on_single_word", false)

    local function holdLookup()
        local previous = ui.dictionary.dict_window
        assert(ui.highlight:onHold(nil, { ges = "hold", pos = pos }), "The reader did not select the fixture word")
        assert(ui.highlight.selected_text.text == WORD, "The reader selected a different word")
        ui.highlight:onHoldRelease()
        return popupFor(ui, previous)
    end

    local popup = holdLookup()
    assert(store:getWord(WORD).lookup_count == 1, "First long press did not record one lookup")
    local saved_hint = plugin:hintFor(WORD)
    if probe_bundled then
        assert(saved_hint == "a confusing problem or puzzle", "Bundled hint was not persisted/read: " .. tostring(saved_hint))
        assert(plugin:hintDictionary() == "lexiread-hints")
        assert(store:wordDefinition(WORD, "lexiread-hints") == "a confusing problem or puzzle")
    else
        assert(saved_hint, "StarDict result did not create a Word Wise hint")
    end
    if expected_hint then
        assert(saved_hint:find(expected_hint, 1, true), "Unexpected Word Wise hint: " .. saved_hint)
    end
    assert(not overlay.eligible[WORD], "Word marked before the lookup threshold")
    popup:onClose()
    ui.highlight:clear()
    logger.info("LEXIREAD NATIVE CHECK", "long press, StarDict result, threshold")

    popup = holdLookup()
    assert(store:getWord(WORD).lookup_count == 2, "Second long press did not record one lookup")
    local history = store:timeline(WORD, 5, 0)
    assert(#history == 2 and history[1].source == "reading" and history[1].locator ~= ""
        and history[1].excerpt:find(WORD, 1, true), "Reading lookup lacks the EPUB context")
    assert(store:bookCount(WORD) == 1, "Lookups in one EPUB should have one book")
    local known_button = assert(popup.button_table:getButtonById("lexiread_known"), "Mark-known popup button missing")
    local profile_button = assert(popup.button_table:getButtonById("lexiread_lookups"), "Lookup-count popup button missing")
    screenshot("01-dictionary")
    profile_button:onTapSelectButton()
    local profile = waitFor("word profile", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= popup and top.buttons then return top end
    end)
    screenshot("02-word-profile")
    assert(type(profile.title) == "string" and profile.title:find("Definition:", 1, true),
        "Word profile is missing the saved definition")
    assert(profile.title:find("Reading context", 1, true), "Word profile is missing reading context")
    profileButton(profile, _("Close")).callback()
    ui.highlight:clear()
    popup = holdLookup()
    known_button = assert(popup.button_table:getButtonById("lexiread_known"), "Mark-known popup button missing after profile")
    known_button:onTapSelectButton()
    assert(store:getWord(WORD).status == "known", "Mark-known popup button did not change status")
    assert(not overlay.eligible[WORD], "Known word is still eligible for a mark")
    assert(UIManager:getTopmostVisibleWidget() ~= popup, "Mark-known popup did not close")
    dismissInfoMessage()
    ui.highlight:clear()
    UIManager:forceRePaint()
    assert(not markFor(overlay, false), "Known word still has a painted mark")
    logger.info("LEXIREAD NATIVE CHECK", "lookup history and mark-known popup")

    plugin:changeSetting("reopen_known", 0)
    popup = holdLookup()
    assert(store:getWord(WORD).status == "known", "A lookup resumed tracking while the setting was off")
    assert(not popup.button_table:getButtonById("lexiread_known"), "Mark-known button is visible for a known word")
    profile_button = assert(popup.button_table:getButtonById("lexiread_lookups"), "Known word has no profile button")
    profile_button:onTapSelectButton()
    profile = assert(UIManager:getTopmostVisibleWidget(), "Known-word profile did not open")
    -- Simulate a word that crossed the threshold while known and therefore
    -- missed its automatic card; resuming from the profile must re-check it.
    store:write("DELETE FROM cards WHERE word_key = ?", WORD)
    assert(not store:query("SELECT 1 FROM cards WHERE word_key = ?", WORD)[1], "Card setup failed")
    profileButton(profile, _("Start helping again")).callback()
    assert(store:getWord(WORD).status == "tracked", "Word profile did not resume tracking")
    assert(store:query("SELECT 1 FROM cards WHERE word_key = ?", WORD)[1],
        "Resuming did not recreate the missed card")
    profile = assert(UIManager:getTopmostVisibleWidget(), "Reactivated profile did not open")
    profileButton(profile, _("Close")).callback()
    ui.highlight:clear()
    logger.info("LEXIREAD NATIVE CHECK", "automatic resumption disabled, manual resumption via word profile")

    plugin:changeSetting("reopen_known", 1)
    popup = holdLookup()
    known_button = assert(popup.button_table:getButtonById("lexiread_known"), "Resumed word lacks the mark-known button")
    known_button:onTapSelectButton()
    assert(store:getWord(WORD).status == "known", "Second mark-known action did not change status")
    dismissInfoMessage()
    ui.highlight:clear()
    popup = holdLookup()
    assert(store:getWord(WORD).status == "tracked", "A lookup did not resume tracking while the setting was on")
    popup:onClose()
    ui.highlight:clear()
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()

    local mark = assert(markFor(overlay, true), "Reactivated word has no painted Word Wise hint")
    screenshot("03-word-wise")
    local mark_pos, hint_pos = center(mark.word.boxes[1]), center(mark.hint_box)
    assert(hint_pos.y < mark_pos.y, "Word Wise hint should be above the marked word")
    logger.info("LEXIREAD NATIVE CHECK", "automatic resumption enabled, painted Word Wise hint")

    local function tapLookup(position)
        local count = store:getWord(WORD).lookup_count
        local previous = ui.dictionary.dict_window
        local deadline = ui.highlight and ui.highlight._zen_highlight_tap_until
        if deadline then
            -- ZenOS suppresses reader taps for 600 ms after a hold release.
            -- Keep this probe inside that window so removing the LexiRead
            -- adapter turns this step red instead of silently passing late.
            assert(deadline > require("ui/time").now(),
                "The ZenOS tap-suppression window closed before the hint tap")
        end
        UIManager:sendEvent(Event:new("Gesture", { ges = "tap", pos = position, time = UIManager:getTime() }))
        local tapped = popupFor(ui, previous)
        assert(store:getWord(WORD).lookup_count == count + 1, "Inline tap did not record exactly one lookup")
        tapped:onClose()
        UIManager:setDirty(ui.dialog, "ui")
        UIManager:forceRePaint()
    end

    tapLookup(hint_pos)
    tapLookup(mark_pos)
    logger.info("LEXIREAD NATIVE CHECK", "painted hint tap and marked word tap")

    plugin:changeSetting("hint_position", 2)
    UIManager:forceRePaint()
    mark = assert(markFor(overlay, true), "Below-word hint was not painted")
    hint_pos = center(mark.hint_box)
    assert(hint_pos.y > center(mark.word.boxes[1]).y, "Word Wise hint should be below the marked word")
    screenshot("04-word-wise-below")
    tapLookup(hint_pos)
    logger.info("LEXIREAD NATIVE CHECK", "below-word Word Wise hint and tap")

    -- The second book places the word on a tight first line. A longer
    -- real-dictionary gloss can legitimately be dropped below the word there,
    -- so use the above position for the cross-book hint assertion.
    plugin:changeSetting("hint_position", 1)
    UIManager:forceRePaint()
    local count = store:getWord(WORD).lookup_count
    local hint = store:wordHint(WORD, dictionary_name)
    local first_reader = ui
    local second_file = ui.document.file:gsub("/first%.epub$", "/second.epub")
    ui:switchDocument(second_file, true)
    ui = waitFor("second EPUB ReaderUI", 20, function()
        local instance = ReaderUI.instance
        if instance and instance ~= first_reader and instance.document.file == second_file
            and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end, visibleWidget)
    plugin = assert(ui.lexiread, "Second ReaderUI did not load LexiRead")
    overlay = assert(plugin.overlay, "Second EPUB has no overlay")
    store = plugin:database()
    assert(store:getWord(WORD).lookup_count == count and store:wordHint(WORD, dictionary_name) == hint,
        "Lookup count or dictionary hint was not preserved across EPUBs")
    showFirstMatch(ui)
    mark = assert(markFor(overlay, true), "Tracked word does not have a Word Wise hint in the second EPUB")
    screenshot("05-second-book")
    tapLookup(center(mark.hint_box))
    assert(store:bookCount(WORD) == 2, "Reading lookups did not record both books")
    local latest = store:timeline(WORD, 1, 0)[1]
    assert(latest.book_title == "LexiRead Test Two" and latest.excerpt:find(WORD, 1, true),
        "Lookup context does not refer to the second EPUB")
    logger.info("LEXIREAD NATIVE CHECK", "persisted count, hint, and reading context across both EPUBs")

    ui.highlight:clear()
    pos = center(showFirstMatch(ui))
    pos.x, pos.y = pos.x + ui.view.state.offset.x, pos.y + ui.view.state.offset.y
    popup = holdLookup()
    profile_button = assert(popup.button_table:getButtonById("lexiread_lookups"), "Timeline profile button missing")
    profile_button:onTapSelectButton()
    local profile = waitFor("word profile for timeline", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= popup and top.buttons then return top end
    end, visibleWidget)
    profileButton(profile, _("Lookup history")).callback()
    local timeline = waitFor("lookup timeline", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= profile and type(top.title) == "string"
            and top.title:find("Lookups for", 1, true) then return top end
    end, visibleWidget)
    screenshot("06-timeline")
    local timeline_back
    for item_index, item in ipairs(timeline.items or timeline.item_table or {}) do
        if item.text == _("Back to word") then timeline_back = item end
    end
    assert(timeline_back, "Timeline must expose Back to word")
    timeline_back.callback()
    profile = UIManager:getTopmostVisibleWidget()
    assert(profile and profile.buttons, "Back to word must return to the profile")
    profileButton(profile, _("Lookup history")).callback()
    timeline = waitFor("lookup timeline for jump", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= profile and type(top.title) == "string"
            and top.title:find("Lookups for", 1, true) then return top end
    end, visibleWidget)
    local jump_item
    for item_index, item in ipairs(timeline.items or timeline.item_table or {}) do
        if item.callback and item.mandatory then
            jump_item = item
            break
        end
    end
    assert(jump_item, "Lookup timeline has no jumpable entry")
    local before_page = ui.document:getCurrentPage()
    jump_item.callback()
    waitFor("return to reading page", 3, function()
        return UIManager:getTopmostVisibleWidget() == ui
    end, visibleWidget)
    assert(ui.document:getCurrentPage() == before_page, "Jump Back should return to the saved page")
    UIManager:forceRePaint()
    logger.info("LEXIREAD NATIVE CHECK", "word profile timeline and Jump Back")

    require("lexiread/bookstats").show(plugin)
    local stats = widgetTitled(_("This book"), "This book screen")
    screenshot("07-this-book")
    UIManager:close(stats)
    UIManager:forceRePaint()

    require("lexiread/library").show(plugin)
    local library = widgetTitled(_("My words"), "My words screen")
    screenshot("08-library")
    UIManager:close(library)
    UIManager:forceRePaint()

    require("lexiread/review").show(plugin)
    local review = waitFor("Review screen", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and type(top.title) == "string" and top.title:find("^Review") then return top end
    end, visibleWidget)
    screenshot("09-review")
    local reveal = assert(buttonByText(review, _("Show meaning")), "Review reveal button missing")
    reveal.callback()
    local answer = waitFor("review answer", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= review and type(top.title) == "string" and top.title:find("^Review") then return top end
    end, visibleWidget)
    local full_entry = assert(store:reviewEntry(WORD, plugin:reviewDictionary()), "No full StarDict entry was saved")
    assert(answer.text:find(full_entry, 1, true), "Review did not render the full StarDict entry")
    screenshot("10-review-answer")
    local grade = assert(buttonByText(answer, _("Good")), "Review grade button missing")
    grade.callback()
    local card = store:query("SELECT reviews, due_at FROM cards WHERE word_key = ?", WORD)[1]
    assert(card and card.reviews == 1 and card.due_at > os.time(), "Review grade was not saved")
    local completion = waitFor("Review completion", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.title == _("Review complete") then return top end
    end, visibleWidget)
    screenshot("10-review-complete")
    local undo = assert(buttonByText(completion, _("Undo last grade")), "Review completion lacks Undo")
    undo.callback()
    card = store:query("SELECT reviews, due_at FROM cards WHERE word_key = ?", WORD)[1]
    assert(card and card.reviews == 0 and card.due_at <= os.time(), "Review undo did not restore the card")
    local restored = waitFor("restored Review card", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and type(top.title) == "string" and top.title:find("^Review") then return top end
    end, visibleWidget)
    assert(buttonByText(restored, _("Close"))).callback()
    assert(not plugin.review_session, "Closing Review must end its session")
    UIManager:forceRePaint()

    local Review = require("lexiread/review")
    local Schedule = require("lexiread/schedule")
    local original_limit = Schedule.NEW_PER_DAY
    Schedule.NEW_PER_DAY = 1
    assert(store:recordReadingLookup({ word = "ubiquitous", time = os.time() }))
    store:saveDefinition("ubiquitous", dictionary_name, "Present almost everywhere.", "Present almost everywhere.")
    store:createEligibleCards(1, dictionary_name, os.time(), "ubiquitous")

    local limited_review = Review.show(plugin)
    assert(buttonByText(limited_review.viewer, _("Show meaning"))).callback()
    coroutine.yield(0.5)
    assert(buttonByText(limited_review.viewer, _("Good"))).callback()
    local limit_view = widgetTitled(_("Review"), "daily limit")
    assert(limit_view.text:find("Daily new-card limit", 1, true))
    assert(buttonByText(limit_view, _("Back to LexiRead"))).callback()
    require("lexiread/hub").close()
    assert(Review.show(plugin) == limited_review, "Back must preserve the same daily-limit review session")
    local resumed_limit = widgetTitled(_("Review"), "daily limit after Back")
    assert(resumed_limit.text:find("Daily new-card limit", 1, true))
    screenshot("10-review-daily-limit")
    assert(buttonByText(resumed_limit, _("Undo last grade")), "Undo missing after leaving the daily-limit screen").callback()
    assert(store:reviewCard(WORD).reviews == 0, "Undo after Back should restore the graded card")
    assert(buttonByText(limited_review.viewer, _("Close"))).callback()
    Schedule.NEW_PER_DAY = original_limit
    logger.info("LEXIREAD NATIVE CHECK", "daily new-card limit, Back, and Undo")

    ui.menu:onShowMenu()
    local main_menu = waitFor("reader main menu", 5, function()
        local widget = ui.menu.menu_container and ui.menu.menu_container[1]
        if widget and widget.tab_item_table then return widget end
    end, visibleWidget)
    local function findMenu(items, label)
        for item_index, item in ipairs(items or {}) do
            if item.text == label then return item end
            local found = findMenu(item.sub_item_table, label)
            if found then return found end
        end
    end
    local lexiread_item = ui.menu.menu_items and ui.menu.menu_items.lexiread
        or findMenu(main_menu.tab_item_table, _("LexiRead"))
    assert(lexiread_item, "LexiRead menu item missing")
    assert(lexiread_item.callback, "LexiRead must expose its canonical home action")
    local Hub = require("lexiread/hub")
    lexiread_item.callback()
    local hub = assert(Hub.current, "LexiRead home did not open")
    assert(hub.title == _("LexiRead"), "LexiRead home title mismatch")
    UIManager:forceRePaint()
    screenshot("11-main-menu")
    local function hubButton(widget, label)
        for row_index, row in ipairs(widget.buttons or {}) do
            for button_index, button in ipairs(row) do
                if button.text == label or (type(button.text) == "string"
                    and button.text:find(label, 1, true) == 1) then return button end
            end
        end
    end
    local wordwise_button = assert(hubButton(hub, _("Word Wise")), "Hub Word Wise action missing")
    wordwise_button.callback()
    local wordwise_hub = assert(Hub.current, "Word Wise settings did not open")
    assert(wordwise_hub.title == _("Word Wise"), "Word Wise title mismatch")
    assert(hubButton(wordwise_hub, _("Definition dictionary")), "Definition dictionary missing")
    local definitions_button = assert(hubButton(wordwise_hub, _("Definitions on page")),
        "Word Wise definitions group missing")
    assert(definitions_button.callback, "Definitions group must open")
    definitions_button.callback()
    local definitions_hub = assert(Hub.current, "Definitions settings did not open")
    assert(type(definitions_hub.title) == "string"
        and definitions_hub.title:find(_("Definitions on page"), 1, true) == 1,
        "Definitions title mismatch")
    assert(hubButton(definitions_hub, _("Show definitions")), "Definition settings must stay in the hub")
    UIManager:forceRePaint()
    screenshot("12-word-wise-menu")
    local back = assert(hubButton(definitions_hub, _("Back")), "Nested settings need Back")
    back.callback()
    local wordwise_again = assert(Hub.current, "Word Wise did not reopen")
    assert(wordwise_again.title == _("Word Wise"), "Back must return to Word Wise")
    local home_back = assert(hubButton(wordwise_again, _("Back to LexiRead")), "Word Wise must return home")
    home_back.callback()
    local home_again = assert(Hub.current, "LexiRead home did not reopen")
    assert(home_again.title == _("LexiRead"), "Back must return to LexiRead")
    local about_button = assert(hubButton(home_again, _("About and updates")), "About and updates action missing")
    about_button.callback()
    local about = assert(Hub.current, "About and updates did not open")
    assert(about.title == _("About and updates"), "About title mismatch")
    assert(hubButton(about, _("Check for updates")), "Check for updates action missing")
    UIManager:forceRePaint()
    screenshot("13-about-updates")
    UIManager:close(UIManager:getTopmostVisibleWidget())
    UIManager:forceRePaint()
    logger.info("LEXIREAD NATIVE CHECK", "This book, library, review, grade, root, Word Wise and About menus")
end

local probe = coroutine.create(run)
local function step()
    local ok, delay = coroutine.resume(probe)
    if not ok then
        logger.err("LEXIREAD NATIVE FAIL", debug.traceback(probe, tostring(delay)))
        local captured, screenshot_error = pcall(screenshot, "00-failure")
        if not captured then logger.err("LEXIREAD NATIVE SCREENSHOT ERROR", screenshot_error) end
        UIManager:quit(1)
    elseif coroutine.status(probe) == "dead" then
        logger.info("LEXIREAD NATIVE PASS", dictionary_name)
        UIManager:quit(0)
    else
        UIManager:scheduleIn(delay, step)
    end
end

UIManager:scheduleIn(0.2, step)
