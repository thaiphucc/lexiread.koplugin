-- Run as a KOReader user patch. Set LEXIREAD_REAL_BOOK_MODE=regression.
--
-- Native real-book regressions for two issues that deterministic fixtures
-- cannot cover end to end:
--
-- * Alice: exact surface "May" in "as this is May" must request the month
--   gloss, paint that gloss, and keep lowercase "may" independent.
-- * Sherlock: with Auto Hints off, exact phrase "right angle" must be
--   requested, painted as a manual phrase, and counted once when tapped.
--
-- The caller supplies the real EPUB, the shared en-en StarDict, and the
-- disposable profile. Screenshots and a JSON report are written to
-- LEXIREAD_REAL_BOOK_OUTPUT.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "regression" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local UIManager = require("ui/uimanager")
local logger = require("logger")

-- Disposable native probes must terminate even when KOReader's SDL/FFI
-- teardown hangs after UIManager exits. Reports and screenshots are already
-- flushed before these paths run.
local function quitNow(code)
    pcall(function() UIManager:quit(code) end)
    io.stdout:flush()
    io.stderr:flush()
    os.exit(code, true)
end

D.finish = function(marker, ...)
    logger.info(marker, D.book, ...)
    quitNow(0)
end

D.fail = function(err)
    logger.err("LEXIREAD REAL BOOK FAIL", D.book, D.mode,
        debug.traceback(tostring(err)))
    pcall(D.screenshot, "00-failure")
    quitNow(1)
end
local Hints

local function hints()
    Hints = Hints or require("lexiread/hints")
    return Hints
end

local MONTH_MAY = "the month between April and June"
local RIGHT_ANGLE_HINT = "an angle of 90 degrees"


local function exactOccurrence(word, context)
    -- D.findTargets lowercases its comparison, so it cannot represent a
    -- case-distinct target such as May. Search the native index directly and
    -- require the exact selected surface and source context.
    local document = assert(D.ui.document)
    local found = {}
    local hits = document:findAllText(word, false, 0, 1000, false, 0x00FF) or {}
    for _, hit in ipairs(hits) do
        local finish = document:getNextVisibleWordEnd(hit.start)
        local selected = finish and document:getTextFromXPointers(hit.start, finish, false)
        if finish and document:compareXPointers(hit.start, finish) == 1 and selected == word then
            local text = document:getTextFromXPointer(hit.start)
            if not context or (type(text) == "string" and text:find(context, 1, true)) then
                found[#found + 1] = {
                    hit = { start = hit.start, ["end"] = finish },
                    page = document:getPageFromXPointer(hit.start),
                    selected = selected,
                }
            end
        end
    end
    assert(#found > 0, "Exact real-book occurrence is missing: " .. word
        .. (context and (" in " .. context) or ""))
    return found[1]
end

local function popupForExact(word, previous)
    return D.waitFor("dictionary popup for " .. word, 15, function()
        local popup = D.ui.dictionary.dict_window
        if popup and popup ~= previous and UIManager:getTopmostVisibleWidget() == popup then
            local surface = popup.word or popup.lookupword or ""
            assert(surface == word, "Popup lost the selected surface: " .. tostring(surface))
            return popup
        end
    end)
end

local function findPopupResult(popup, source, word)
    for _, result in ipairs(popup.results or {}) do
        if result.dict == source and result.word == word then return result end
    end
end

local function assertVisiblePopup(popup)
    assert(UIManager:getTopmostVisibleWidget() == popup,
        "Dictionary popup is not the topmost visible widget")
end

local function assertDistinctScreenshot(first, second)
    local function bytes(path)
        local file = assert(io.open(path, "rb"))
        local data = file:read("*a")
        file:close()
        return data
    end
    assert(bytes(first) ~= bytes(second),
        "Popup screenshot is identical to the reading-page screenshot: " .. second)
end

local function phraseOccurrence(phrase, context)
    local document = assert(D.ui.document)
    local hits = document:findAllText(phrase, true, 0, 1000, false, 0x00FF) or {}
    for _, hit in ipairs(hits) do
        local selected = document:getTextFromXPointers(hit.start, hit["end"], false)
        local text = document:getTextFromXPointer(hit.start)
        if selected and selected:lower() == phrase
            and (not context or (type(text) == "string" and text:find(context, 1, true))) then
            return { hit = { start = hit.start, ["end"] = hit["end"] },
                page = document:getPageFromXPointer(hit.start), selected = selected }
        end
    end
    error("Exact real-book phrase is missing: " .. phrase
        .. (context and (" in " .. context) or ""))
end

local function closePopup(popup)
    if popup then pcall(function() popup:onClose() end) end
    if D.ui.highlight then D.ui.highlight:clear() end
    D.closeToReader()
end

local function storeWord(word)
    -- Read the store without D.refreshStore(): its waitReader closes any
    -- open popup, which would invalidate visual popup evidence.
    D.store = assert(D.plugin:database())
    return D.store:getWord(word)
end

local function screenshotPath(name)
    assert(D.screenshot_dir and D.screenshot_dir ~= "", "Set LEXIREAD_NATIVE_SCREENSHOTS")
    return D.screenshot_dir .. "/" .. name .. ".png"
end

local function runAlice()
    -- Seed the ordinary lowercase word as known/hidden first. Requesting the
    -- capitalized month must not revive or otherwise mutate that row.
    D.refreshStore()
    D.store:recordReadingLookup{
        word = "may", time = os.time(), path = D.ui.document.file,
        title = "Alice seeded lowercase control", excerpt = "lowercase may control",
    }
    D.store:setStatus("may", "known")
    D.plugin.popup_key = nil
    D.plugin:refreshOverlay(true)
    D.flush()
    local seeded = assert(D.store:getWord("may"), "lowercase may seed is missing")
    assert(seeded.status == "known" and seeded.hint_requested == 0,
        "lowercase may must start known and hidden")
    local seeded_count = seeded.lookup_count

    local H = hints()
    local month_hint = H.lookup("May")
    assert(month_hint == MONTH_MAY, "bundled month gloss is wrong: " .. tostring(month_hint))
    assert(month_hint ~= H.lookup("may"),
        "capitalized May must not use the lowercase modal gloss")

    local target = exactOccurrence("May", "as this is May")
    D.last_hit = target.hit
    D.gotoTarget(target.hit)
    D.flush()

    assert(D.plugin:requestWordHint("May"), "requestWordHint rejected exact May")
    D.plugin:refreshOverlay(true)
    D.flush()
    local item = D.waitForRendered("May", true, 8)
    assert(item, "exact May did not paint its requested hint")
    assert(item.word.key == "May" and item.word.text == "May",
        "painted token lost the capitalized surface: " .. tostring(item.word.text))
    assert(item.hint_text == month_hint,
        "painted May gloss is not the month: " .. tostring(item.hint_text))
    assert(item.hint_text ~= H.lookup("may"),
        "painted May gloss fell back to lowercase may")
    logger.info("LEXIREAD REGRESSION ALICE MAY PAINT", item.word.pos0, item.word.pos1,
        item.hint_text)
    D.screenshot("alice-may-requested-hint")

    local previous = D.tapItem(item)
    -- D.popupFor lowercases the popup surface; May's case is the behavior
    -- under test, so assert the exact popup surface here.
    local popup = popupForExact("May", previous)
    assertVisiblePopup(popup)
    local bundled = assert(findPopupResult(popup, "lexiread-hints", "May"),
        "No exact-case lexiread-hints result for May")
    assert(bundled.definition == MONTH_MAY,
        "May's bundled result is not the month: " .. tostring(bundled.definition))
    assert((popup.results or {})[1] == bundled,
        "May's month result is not first; StarDict answered with "
        .. tostring((popup.results or {})[1] and (popup.results or {})[1].word))
    assert(popup.results and #popup.results >= 2,
        "Native en-en results were discarded instead of preserved")
    assert(not (bundled.definition or ""):lower():find("surname"),
        "May popup still shows the Lemay surname entry")
    D.assertPopupSource(popup, "en-en", "May")
    local surface = popup.word or popup.lookupword
    assert(surface == "May", "popup lost the selected surface May: " .. tostring(surface))
    logger.info("LEXIREAD REGRESSION ALICE MAY POPUP", surface,
        "first", popup.results[1].word, popup.results[1].dict,
        "native_results", #popup.results - 1)
    D.screenshot("alice-may-popup")
    assertDistinctScreenshot(screenshotPath("alice-may-requested-hint"),
        screenshotPath("alice-may-popup"))

    local month = assert(storeWord("May"), "May was not tracked")
    assert(month.key == "May" and month.status == "tracked" and month.hint_requested == 1,
        "May tracking state is wrong")
    local lower = assert(storeWord("may"), "lowercase may disappeared")
    assert(lower.status == "known", "requesting May changed lowercase may status")
    assert(lower.hint_requested == 0, "requesting May marked lowercase may as a hint")
    assert(lower.lookup_count == seeded_count,
        "requesting May changed lowercase may lookup count")
    assert(D.plugin.overlay.eligible["may"] == nil,
        "known lowercase may became a visible mark")
    logger.info("LEXIREAD REGRESSION ALICE MAY STORE", month.status,
        month.hint_requested, lower.status, lower.lookup_count)
    closePopup(popup)

    return {
        case = "alice-may-case",
        occurrence = "as this is May",
        hint = item.hint_text,
        popup_surface = surface,
        popup_source = "en-en",
        popup_first_result = {
            dict = popup.results[1].dict,
            word = popup.results[1].word,
            definition = popup.results[1].definition,
        },
        native_results_preserved = #popup.results - 1,
        tracked_key = month.key,
        lowercase = {
            status = lower.status,
            hint_requested = lower.hint_requested,
            lookup_count = lower.lookup_count,
        },
    }
end

local function runSherlock()
    D.plugin:changeSetting("auto_hints", 0)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:refreshOverlay(true)
    D.flush()
    assert(D.plugin:setting("auto_hints") == 0, "Auto Hints did not turn off")

    local phrase = "right angle"
    local H = hints()
    local expected = H.lookup(phrase)
    assert(expected == RIGHT_ANGLE_HINT,
        "bundled phrase gloss is wrong: " .. tostring(expected))
    assert(D.plugin:requestWordHint(phrase), "requestWordHint rejected exact phrase")
    D.plugin:refreshOverlay(true)

    local target = phraseOccurrence(phrase, "turned at a right angle at the farther end")
    D.last_hit = target.hit
    D.gotoTarget(target.hit)
    D.flush()
    local item = D.waitForRendered(phrase, true, 8)
    assert(item, "manual phrase did not paint with Auto Hints off")
    assert(item.auto == false, "manual phrase was painted as automatic")
    assert(item.word.key == phrase and item.word.text == phrase,
        "painted phrase surface is wrong: " .. tostring(item.word.text))
    assert(item.hint_text == expected,
        "painted phrase gloss is wrong: " .. tostring(item.hint_text))
    logger.info("LEXIREAD REGRESSION SHERLOCK PHRASE PAINT", item.word.pos0,
        item.word.pos1, item.hint_text)
    D.screenshot("sherlock-right-angle-manual-hint")

    local before = storeWord(phrase)
    local before_count = before and before.lookup_count or 0
    local previous = D.tapItem(item)
    local popup = D.popupFor(phrase, previous)
    assertVisiblePopup(popup)
    D.assertPopupSource(popup, "en-en", phrase)
    local surface = popup.word or popup.lookupword
    assert(surface and surface:lower() == phrase,
        "popup lost the selected phrase: " .. tostring(surface))
    local en_en = assert(findPopupResult(popup, "en-en", "right angle"),
        "No exact en-en right angle result")
    assert((en_en.definition or ""):lower():find("90 degree", 1, true),
        "en-en popup does not show the angle meaning: " .. tostring(en_en.definition))
    assert(popup.lookupword == "right angle",
        "Popup display headword is wrong: " .. tostring(popup.lookupword))
    logger.info("LEXIREAD REGRESSION SHERLOCK PHRASE POPUP", surface,
        "en-en", en_en.word)
    D.screenshot("sherlock-right-angle-popup")
    assertDistinctScreenshot(screenshotPath("sherlock-right-angle-manual-hint"),
        screenshotPath("sherlock-right-angle-popup"))

    local after = assert(storeWord(phrase), "phrase lookup was not tracked")
    assert(after.lookup_count == before_count + 1,
        "phrase tap did not add exactly one lookup: " .. tostring(after.lookup_count))
    logger.info("LEXIREAD REGRESSION SHERLOCK PHRASE TAP", surface,
        "lookups", before_count, after.lookup_count)
    closePopup(popup)

    -- Native negative coverage: the only real "right angle" occurrence in
    -- this book is the exact whitespace-joined one above. There is no
    -- punctuation- or paragraph-adjacent near miss to navigate, so native
    -- negative joining coverage is a documented gap. Deterministic
    -- tests/overlay.lua phrase fixtures cover punctuation/paragraph joins.
    return {
        case = "sherlock-right-angle-phrase",
        occurrence = "turned at a right angle at the farther end",
        auto_hints = D.plugin:setting("auto_hints"),
        hint = item.hint_text,
        popup_surface = surface,
        popup_source = "en-en",
        lookup_count = after.lookup_count,
        negative_native = "no suitable punctuation/paragraph-adjacent real occurrence; deterministic overlay fixtures cover it",
    }
end

local CASES = { alice = runAlice, sherlock = runSherlock }

D.run(function()
    D.open()
    local run = assert(CASES[D.book], "No regression case for book: " .. D.book)
    local report = run()
    report.book = D.book
    report.mode = "regression"
    report.status = "pass"
    report.font_size = D.font_size
    report.line_spacing = D.line_spacing
    D.writeJson(D.output .. "/regression-report.json", report)
    logger.info("LEXIREAD REAL BOOK REGRESSION PASS", D.book, report.case)
    D.finish("LEXIREAD REAL BOOK REGRESSION PASS", D.book, report.case)
end, function(err)
    D.writeJson(D.output .. "/regression-report.json", {
        book = D.book, mode = "regression", status = "fail", failure = err,
    })
end)