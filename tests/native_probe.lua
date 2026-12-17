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

local function markFor(overlay, want_hint, word)
    assert(not overlay.failed, "Word Wise paint failed. See the LexiRead overlay warning")
    word = word or WORD
    for item_index, item in ipairs(overlay.rendered or {}) do
        if item.word.key == word and (not want_hint or item.hint_box) then return item end
    end
end

local function showText(ui, word)
    local results = ui.document:findAllText(word, true, 0, 5, false, 0x00FF)
    local match = assert(results and results[1], word .. " is missing from fixture")
    ui.rolling:onGotoXPointer(match.start)
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()
    local boxes = ui.document:getScreenBoxesFromPositions(match.start, match["end"], true)
    return assert(boxes[1], word .. " has no visible selection box")
end

local function showFirstMatch(ui)
    return showText(ui, WORD)
end

local function profileButton(dialog, label)
    for row_index, row in ipairs(dialog.buttons_table or {}) do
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
        if top and top ~= popup and top.text_format == "html" then return top end
    end)
    screenshot("02-word-profile")
    assert(profile.title == WORD and profile.text:find("Definition", 1, true),
        "Word profile is missing the saved definition")
    assert(profile.text:find("Reading context", 1, true), "Word profile is missing reading context")
    profile:onClose()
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
    profile:onClose()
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
    local first_file = ui.document.file
    local second_file = first_file:gsub("/first%.epub$", "/second.epub")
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
        if top and top ~= popup and top.text_format == "html" then return top end
    end, visibleWidget)
    profileButton(profile, _("Lookup history")).callback()
    local timeline = waitFor("lookup timeline", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= profile and type(top.title) == "string"
            and top.title:find("Lookups for", 1, true) then return top end
    end, visibleWidget)
    screenshot("06-timeline")
    assert(type(timeline.onClose) == "function", "Timeline Back must return to the word")
    timeline:onClose()
    profile = UIManager:getTopmostVisibleWidget()
    assert(profile and profile.text_format == "html", "Back to word must return to the profile")
    profileButton(profile, _("Lookup history")).callback()
    timeline = waitFor("lookup timeline for jump", 3, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= profile and type(top.title) == "string"
            and top.title:find("Lookups for", 1, true) then return top end
    end, visibleWidget)
    local function lookupItem(menu, book_title)
        for index, event in ipairs(menu.events) do
            if event.book_title == book_title then return menu.rows[index] end
        end
        error("Lookup timeline has no entry for " .. book_title)
    end
    local jump_item = lookupItem(timeline, latest.book_title)
    local saved_page = ui.document:getPageFromXPointer(latest.locator)
    local other_page = saved_page == 1 and 2 or 1
    ui.rolling:onGotoPage(other_page)
    assert(ui.document:getCurrentPage() == other_page, "Native fixture must have another page")
    jump_item:onLookupHold()
    local context = widgetTitled(latest.book_title, "saved passage context")
    assert(not buttonByText(context, _("Open passage")), "Holding must only show the excerpt")
    assert(context.text:find(WORD, 1, true), "Holding a row must show the saved context")
    profileButton(context, _("Back")).callback()
    assert(UIManager:getTopmostVisibleWidget() == timeline)
    jump_item:onLookupTap()
    local options = widgetTitled(latest.book_title, "saved passage options")
    assert(ui.document:getCurrentPage() == other_page, "Opening options must preserve the reader position")
    profileButton(options, _("Cancel")).callback()
    assert(UIManager:getTopmostVisibleWidget() == timeline, "Cancel must return to lookup history")
    jump_item:onLookupTap()
    options = widgetTitled(latest.book_title, "saved passage options")
    screenshot("06b-lookup-context")
    profileButton(options, _("Open passage")).callback()
    waitFor("return to reading page", 3, function()
        return UIManager:getTopmostVisibleWidget() == ui
    end, visibleWidget)
    assert(ui.document:getCurrentPage() == saved_page, "Open passage must return to the saved page")
    UIManager:forceRePaint()
    logger.info("LEXIREAD NATIVE CHECK", "lookup context, cancel, and same-book jump")

    require("lexiread/bookstats").show(plugin)
    local stats = widgetTitled(_("This book"), "This book screen")
    screenshot("07-this-book")
    UIManager:close(stats)
    UIManager:forceRePaint()

    require("lexiread/library").show(plugin)
    local library = widgetTitled(_("My words"), "My words screen")
    assert(library.custom_title_bar.actions[1].text == "Search")
    assert(not library.is_enable_shortcut and library.item_table[1].text == WORD)
    screenshot("08-library")
    local library_word = library.item_table[1]
    library:onMenuHold(library_word)
    assert(library_word.help_body and library_word.help_body:find("profile", 1, true),
        "Holding a word must show contextual help")
    local help_dialog = waitFor("library hold help", 5, function()
        local top = UIManager:getTopmostVisibleWidget()
        if top and top.buttons and top.title and top.title:find(library_word.help_title, 1, true) then
            return top
        end
    end, visibleWidget)
    assert(help_dialog)
    UIManager:close(help_dialog)
    library_word.hold_callback()
    timeline = widgetTitled("Lookups for " .. WORD, "history shortcut")
    local first_item = lookupItem(timeline, "LexiRead Test One")
    first_item:onLookupTap()
    options = widgetTitled("LexiRead Test One", "cross-book passage options")
    assert(ReaderUI.instance == ui, "Opening options for another book must keep the current book open")
    profileButton(options, _("Open passage")).callback()
    local reopened_reader = waitFor("first book after passage jump", 20, function()
        local instance = ReaderUI.instance
        if instance and instance.document and instance.document.file == first_file
            and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end, visibleWidget)
    local expected_page = reopened_reader.document:getPageFromXPointer(history[1].locator)
    assert(reopened_reader.document:getCurrentPage() == expected_page, "Cross-book jump must open the saved page")
    reopened_reader:switchDocument(second_file, true)
    ui = waitFor("second book after passage jump test", 20, function()
        local instance = ReaderUI.instance
        if instance and instance.document and instance.document.file == second_file
            and UIManager:getTopmostVisibleWidget() == instance then return instance end
    end, visibleWidget)
    plugin = assert(ui.lexiread)
    overlay = assert(plugin.overlay)
    store = plugin:database()
    UIManager:forceRePaint()
    logger.info("LEXIREAD NATIVE CHECK", "My words hold and cross-book passage jump")

    local Review = require("lexiread/review")
    local function rowFor(items, label)
        for _, row in ipairs(items) do
            if row.text == label or row.id == label then return row end
        end
    end
    local function openDue(session)
        local row = assert(rowFor(session.list.item_table, WORD), "Expected a due-word row")
        session.list:onMenuSelect(row)
        return assert(session.viewer, "Selecting a word must open its full definition")
    end
    local session = Review.show(plugin)
    assert(not session.viewer and session.list.title == "Review")
    screenshot("09-review")
    local answer = openDue(session)
    local full_entry = assert(store:reviewEntry(WORD, plugin:reviewDictionary()), "No full StarDict entry was saved")
    local html_entry = require("util").htmlEscape(full_entry):gsub("\n", "<br/>")
    assert(answer.text:find(html_entry, 1, true), "Review did not render the full StarDict entry")
    screenshot("10-review-answer")
    coroutine.yield(0.5)
    assert(buttonByText(answer, _("Good")), "Review grade button missing").callback()
    local card = store:reviewCard(WORD)
    assert(card and card.reviews == 1 and card.due_at > os.time(), "Review grade was not saved")
    assert(UIManager:getTopmostVisibleWidget() == session.list and not session.viewer)
    screenshot("10-review-complete")
    assert(session.list.custom_title_bar.actions[1], "Review list lacks Undo").callback()
    card = store:reviewCard(WORD)
    assert(card and card.reviews == 0 and card.due_at <= os.time(), "Review undo did not restore the card")
    session.list:onClose()
    assert(not plugin.review_session, "Closing Review must end its session")

    if dictionary_name == "en-en" then
        local other_source = plugin:defaultReviewDictionary() == "GNU GCIDE Test"
            and "Princeton WordNet Test" or "GNU GCIDE Test"
        local review_menu = plugin:reviewSettingsMenu()
        local answer_menu = assert(rowFor(review_menu, _("Answer")))
        local source_item = assert(rowFor(answer_menu.sub_item_table, _("Answer dictionary")))
        local source_menu = source_item.sub_item_table_func()
        local old_source = select(2, store:reviewEntry(WORD, other_source))
        assert(old_source ~= other_source, "The alternate entry should require a backfill")
        assert(rowFor(source_menu, other_source), "A second StarDict fixture is required").callback()
        local entry = waitFor("alternate definition backfill", 5, function()
            local text, source = store:reviewEntry(WORD, other_source)
            if source == other_source then return text end
        end)
        local alternate_review = Review.show(plugin)
        local alternate_answer = openDue(alternate_review)
        local escaped = require("util").htmlEscape(entry):gsub("\n", "<br/>")
        assert(alternate_answer.text:find(escaped, 1, true),
            "Review must display the complete entry from the selected dictionary")
        assert(plugin:hintDictionary() == dictionary_name and plugin:hintFor(WORD),
            "Changing the Review source must retain the on-page source and its hint")
        screenshot("10-review-alternate-dictionary")
        assert(buttonByText(alternate_answer, _("Back to Review"))).callback()
        alternate_review.list:onClose()
        assert(rowFor(source_menu, _("Follow Word Wise"))).callback()
        waitFor("definition source settled", 5, function() return not plugin.definition_job end)
        logger.info("LEXIREAD NATIVE CHECK", "independent Review and Word Wise dictionary sources")
    end

    local original_limit = plugin:setting("review_new_per_day", 7)
    plugin:changeSetting("review_new_per_day", 2) -- index 2 = 1/day
    assert(plugin:reviewSettings().new_per_day == 1, "Native setting must resolve its index")
    assert(store:recordReadingLookup({ word = "ubiquitous", time = os.time() }))
    store:saveDefinition("ubiquitous", dictionary_name, "Present almost everywhere.", "Present almost everywhere.")
    store:createEligibleCards(1, dictionary_name, os.time(), "ubiquitous")

    local limited = Review.show(plugin)
    answer = openDue(limited)
    coroutine.yield(0.5)
    assert(buttonByText(answer, _("Good"))).callback()
    assert(limited.list.item_table[1].text == _("Daily new-card limit reached"))
    limited.list.custom_title_bar.title_options.left_icon_tap_callback()
    require("lexiread/hub").close()
    assert(Review.show(plugin) == limited, "Back must preserve the daily-limit review session")
    assert(limited.list.item_table[1].text == _("Daily new-card limit reached"))
    screenshot("10-review-daily-limit")
    assert(limited.list.custom_title_bar.actions[1], "Undo missing after leaving Review").callback()
    assert(store:reviewCard(WORD).reviews == 0, "Undo after Back should restore the graded card")
    limited.list:onClose()
    plugin:changeSetting("review_new_per_day", original_limit)
    assert(plugin:reviewSettings().new_per_day == 20, "Restore default new-card limit")
    logger.info("LEXIREAD NATIVE CHECK", "daily new-card limit, Back, and Undo")

    ui.menu:onShowMenu()
    local main_menu = waitFor("reader main menu", 5, function()
        local widget = ui.menu.menu_container and ui.menu.menu_container[1]
        if widget and widget.tab_item_table then return widget end
    end, visibleWidget)
    local lexiread_item = assert(ui.menu.menu_items and ui.menu.menu_items.lexiread, "LexiRead menu item missing")
    assert(lexiread_item.sub_item_table_func, "LexiRead must be a native submenu")
    local function findPath(items)
        for _, item in ipairs(items or {}) do
            if item == lexiread_item or item.id == "lexiread" then return { item } end
            local path = findPath(item.sub_item_table)
            if path then table.insert(path, 1, item); return path end
        end
    end
    local path, tab
    for index, items in ipairs(main_menu.tab_item_table) do
        path = findPath(items)
        if path then tab = index; break end
    end
    if tab then
        main_menu.bar:switchToTab(tab)
        main_menu:switchMenuTab(tab)
        for _, item in ipairs(path) do main_menu:onMenuSelect(item) end
        assert(rowFor(main_menu.item_table, "book"), "Opening LexiRead must show its native submenu")
        screenshot("11-main-menu")
        local wordwise = assert(rowFor(main_menu.item_table, "wordwise"), "Word Wise submenu missing")
        main_menu:onMenuSelect(wordwise)
        assert(rowFor(main_menu.item_table, "Automatic hints"), "Automatic hints settings missing")
        coroutine.yield(0.2)
        UIManager:forceRePaint()
        screenshot("12-word-wise-root")
        assert(plugin:setting("contextual_sense", 1) == 1, "Contextual sense must default to Off")
        local contextual = assert(rowFor(main_menu.item_table, "contextual_sense"),
            "Contextual sense settings missing")
        main_menu:onMenuSelect(contextual)
        assert(rowFor(main_menu.item_table, _("Off")), "Contextual sense Off option missing")
        local contextual_on = assert(rowFor(main_menu.item_table, _("Show in lookup details")),
            "Contextual sense On option missing")
        contextual_on.callback()
        assert(plugin:setting("contextual_sense") == 2,
            "Native contextual sense selection must resolve its index")
        screenshot("12-contextual-sense-menu")
        assert(rowFor(main_menu.item_table, _("Off"))).callback()
        assert(plugin:setting("contextual_sense") == 1, "Contextual sense must restore Off")
        main_menu:backToUpperMenu()
        local definitions = nil
        for _, item in ipairs(main_menu.item_table) do
            if item.text == "Definitions on page" then definitions = item end
        end
        assert(definitions, "Definitions settings missing")
        main_menu:onMenuSelect(definitions)
        assert(rowFor(main_menu.item_table, _("Show definitions")))
        screenshot("12-word-wise-menu")
        main_menu:backToUpperMenu()
        main_menu:backToUpperMenu()
        local about = assert(rowFor(main_menu.item_table, "about"), "Updates submenu missing")
        main_menu:onMenuSelect(about)
        assert(rowFor(main_menu.item_table, _("Check for updates")))
        assert(rowFor(main_menu.item_table, _("Check on book open (once a day)")))
        screenshot("13-about-updates")
        main_menu:onClose()
    else
        -- ZenOS can replace the native tool tabs with its App Launcher.
        local scanner = require("modules/menu/app_launcher/plugin_scan")
        local open = assert(scanner.resolve("lexiread", scanner.SUBMENU), "ZenOS could not open LexiRead's submenu")
        main_menu:onClose()
        local launcher = open()
        assert(launcher and launcher.title == _("LexiRead"), "ZenOS App Launcher did not show LexiRead")
        screenshot("11-main-menu")
        assert(rowFor(launcher.item_table, "book"), "Opening LexiRead must show its submenu")
        local wordwise = assert(rowFor(launcher.item_table, "wordwise"), "Word Wise submenu missing")
        assert(wordwise.sub_item_table or wordwise.sub_item_table_func)
        UIManager:close(launcher)
        local back = plugin:showLexiReadMenu()
        assert(back and rowFor(back.item_table, "book"), "Back must reopen the ZenOS LexiRead submenu")
        UIManager:close(back)
    end
    if main_menu then
        pcall(function() main_menu:onCloseAllMenus() end)
        pcall(function() UIManager:close(main_menu) end)
    end
    for _ = 1, 6 do
        local top = UIManager:getTopmostVisibleWidget()
        if not top or top == ui then break end
        pcall(function() UIManager:close(top) end)
        UIManager:forceRePaint()
    end
    if ui.menu then ui.menu.menu_container = nil end
    UIManager:forceRePaint()
    waitFor("reader after the main menu", 5, function()
        return UIManager:getTopmostVisibleWidget() == ui
    end, visibleWidget)
    logger.info("LEXIREAD NATIVE CHECK", "This book, library, review, grade, root, Word Wise and About menus")

    -- Automatic hints are a separate eligibility path: no lookup history and
    -- no word mark. One line may carry only one automatic hint, so select the
    -- actual rendered candidate rather than assuming a particular word.
    plugin:changeSetting("auto_hints", 1)
    plugin:changeSetting("auto_hint_min_band", 4)
    plugin:changeSetting("hint_spacing", 1)
    ui.font:onSetLineSpace(175)
    local previous_auto_row = store:getWord("ubiquitous")
    local previous_count = previous_auto_row and previous_auto_row.lookup_count or 0
    assert(previous_count < plugin.threshold)
    showText(ui, "ubiquitous")
    local auto_mark = waitFor("painted automatic hint after layout", 5, function()
        UIManager:forceRePaint()
        for _, item in ipairs(overlay.rendered or {}) do
            if item.auto and item.hint_box and item.word.key == "ubiquitous" then return item end
        end
    end, visibleWidget)
    local auto_word = auto_mark.word.key
    assert(auto_mark.auto, "The painted hint was not automatic")
    local auto_before = store:getWord(auto_word)
    assert((auto_before and auto_before.lookup_count or 0) == previous_count,
        "Painting an automatic hint must not record a lookup")
    screenshot("14-auto-hint")
    local auto_popup = ui.dictionary and ui.dictionary.dict_window
    plugin:onInlineTap({ pos = center(auto_mark.hint_box), ges = "tap" })
    local auto_row = assert(store:getWord(auto_word), "Tapping an automatic hint did not record a lookup")
    assert(auto_row.lookup_count == previous_count + 1, "Tapping an automatic hint must record exactly one lookup")
    if ui.dictionary and ui.dictionary.dict_window and ui.dictionary.dict_window ~= auto_popup then
        ui.dictionary.dict_window:onClose()
    end
    UIManager:setDirty(ui.dialog, "ui")
    UIManager:forceRePaint()
    logger.info("LEXIREAD NATIVE CHECK", "automatic hint, hint tap, and no pre-lookup mark")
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
