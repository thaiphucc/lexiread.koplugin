-- Run as a KOReader user patch. Set LEXIREAD_REAL_BOOK_MODE=regression.
--
-- Native real-book regressions for issues that deterministic fixtures cannot
-- cover end to end:
--
-- * Alice: exact surface "May" in "as this is May" must request the month
--   gloss, paint that gloss, and keep lowercase "may" independent.
-- * Alice: in the visible curly contraction "won’t", automatic hints must
--   not attach to native token fragments. A whole-form hint is valid.
-- * Sherlock: with Auto Hints off, exact phrase "right angle" must be
--   requested, painted as a manual phrase, and counted once when tapped.
--
-- The caller supplies the real EPUB, the shared en-en StarDict, and a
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
local SAVAGE_HINT = "fiercely violent"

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

local function runAliceMay()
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

local function nativeKey(text)
    return (text or ""):lower():gsub("’", "'")
end

local function lookupCount(word)
    local row = storeWord(word)
    return row and row.lookup_count or 0
end

local function overlaps(document, first, last, start, finish)
    return document:compareXPointers(first, finish) == 1
        and document:compareXPointers(start, last) == 1
end

local function exactSpan(document, start, finish, expected_start, expected_finish)
    return document:compareXPointers(start, expected_start) == 0
        and document:compareXPointers(finish, expected_finish) == 0
end

local function contractionOccurrence()
    -- Locate the control in the native index, then derive the contraction
    -- from actual selected text between native endpoints. CRE word boundaries
    -- skip punctuation, so concatenating scanner tokens cannot prove "won’t".
    local document = assert(D.ui.document)
    local control = exactOccurrence("savage", "won’t she be savage")
    local previous = {}
    local cursor = control.hit.start
    for _ = 1, 4 do
        local start = document:getPrevVisibleWordStart(cursor)
        assert(start and start ~= "", "Native contraction context is missing")
        local finish = document:getNextVisibleWordEnd(start)
        assert(finish and document:compareXPointers(start, finish) == 1,
            "Could not read native contraction context")
        previous[#previous + 1] = { start = start, finish = finish }
        cursor = start
    end
    assert((document:getTextFromXPointers(previous[1].start, previous[1].finish, false) or "") == "be"
        and (document:getTextFromXPointers(previous[2].start, previous[2].finish, false) or "") == "she",
        "Native contraction is not immediately before 'she be savage'")

    -- previous[3] is the final native token of the contraction: the whole
    -- token for a whole-form contraction, or the suffix for a split one.
    local finish = previous[3].finish
    local start
    for index = 3, #previous do
        local text = document:getTextFromXPointers(previous[index].start, finish, false)
        if nativeKey(text):gsub("%s+$", "") == "won't" then
            start = previous[index].start
            break
        end
    end
    assert(start, "Visible native contraction is not won’t")

    D.last_hit = { start = start, ["end"] = finish }
    local _, page = D.gotoTarget(D.last_hit)
    D.flush()
    assert(page == control.page, "Navigation did not reach the contraction page")
    local boxes = assert(document:getScreenBoxesFromPositions(start, finish, true),
        "Contraction has no visible boxes on the painted page")
    assert(boxes[1], "Contraction has no visible box on the painted page")
    local text = document:getTextFromXPointers(start, finish, false)
    assert(nativeKey(text):gsub("%s+$", "") == "won't",
        "Native contraction span does not contain its apostrophe: " .. tostring(text))

    return {
        document = document,
        start = start,
        finish = finish,
        text = text,
        control_start = control.hit.start,
        control_finish = control.hit["end"],
        page = page,
    }
end

local function fragmentsFor(occurrence)
    -- Collect native scanner tokens overlapping the verified span. This
    -- covers whole-token, split-letter, and split-suffix CRE boundaries.
    local document = occurrence.document
    local fragments = {}
    local start = occurrence.start
    for _ = 1, 8 do
        local finish = document:getNextVisibleWordEnd(start)
        assert(finish and document:compareXPointers(start, finish) == 1,
            "Could not read native contraction fragment")
        if document:compareXPointers(start, occurrence.finish) == 1 then
            fragments[#fragments + 1] = {
                start = start, finish = finish,
                text = document:getTextFromXPointers(start, finish, false),
            }
        end
        if document:compareXPointers(finish, occurrence.finish) ~= 1 then break end
        start = document:getNextVisibleWordStart(start)
        assert(start and start ~= "", "Native contraction fragments are incomplete")
    end
    assert(#fragments > 0, "No native fragment found for the contraction")
    return fragments
end

local function automaticCandidates(occurrence)
    -- Scan the actual painted page before ranking, spacing, geometry, or
    -- paint. A fragment must not be an automatic candidate even if a later
    -- placement rule would hide it.
    local document = occurrence.document
    local page = document:getCurrentPage(true)
    local first = document:getPageXPointer(page)
    local last
    if page < document:getPageCount(true) then
        last = document:getPageXPointer(page + 1)
    end
    local _, automatic = D.overlay:scan(first, last,
        D.ui.view.visible_area.w, D.ui.view.visible_area.h)
    D.plugin:refreshOverlay(true)
    D.flush()
    return automatic
end

local function fragmentOverlap(occurrence, fragments, first, last)
    -- A future automatic hint covering the whole contraction is valid.
    if exactSpan(occurrence.document, first, last, occurrence.start, occurrence.finish) then
        return false
    end
    for _, fragment in ipairs(fragments) do
        if overlaps(occurrence.document, first, last, fragment.start, fragment.finish) then
            return true
        end
    end
    return false
end

local function assertNoFragmentCandidates(occurrence, fragments, automatic)
    local found = {}
    for _, item in ipairs(automatic) do
        assert(item.pos0 and item.pos1, "Automatic candidate lost native geometry")
        assert(not fragmentOverlap(occurrence, fragments, item.pos0, item.pos1),
            "Automatic candidate attached to contraction fragment: "
            .. tostring(item.text) .. " / " .. tostring(item.key))
        found[#found + 1] = {
            key = item.key, text = item.text, order = item.order,
        }
    end
    return found
end

local function assertNoFragmentPaint(occurrence, fragments)
    local painted = {}
    for _, item in ipairs(D.overlay.rendered or {}) do
        if item.auto then
            local word = item.word or {}
            assert(word.pos0 and word.pos1,
                "Automatic painted item lost native geometry")
            assert(not fragmentOverlap(occurrence, fragments, word.pos0, word.pos1),
                "Painted automatic hint attached to contraction fragment: "
                .. tostring(word.text) .. " / " .. tostring(item.hint_text))
            painted[#painted + 1] = {
                key = word.key, text = word.text, hint = item.hint_text,
            }
        end
    end
    return painted
end

local function assertLegitimateControl(occurrence, automatic)
    -- A valid whole-form hint can consume same-line spacing and suppress the
    -- adjacent paint. Assert the native automatic candidate and its resolved
    -- gloss instead of depending on that layout race.
    for _, item in ipairs(automatic) do
        if exactSpan(occurrence.document, item.pos0, item.pos1,
            occurrence.control_start, occurrence.control_finish) then
            assert(item.key == "savage" and item.text == "savage",
                "Adjacent automatic control surface is wrong")
            local hint = D.plugin.auto_hints.hint(item.key, item.auto.canonical, item.text)
            assert(hint == SAVAGE_HINT,
                "Adjacent automatic control lost its gloss: " .. tostring(hint))
            return { key = item.key, text = item.text, hint = hint }
        end
    end
    error("Adjacent legitimate word is not an automatic candidate: savage")
end

local function assertLookupCounts(before)
    for word, count in pairs(before) do
        assert(lookupCount(word) == count,
            "Painting the contraction changed its lookup count: " .. word)
    end
end

local function runAliceContraction()
    D.refreshStore()
    -- Capture counts before navigating to and painting the contraction page.
    local before = {
        ["won't"] = lookupCount("won't"),
        won = lookupCount("won"),
        t = lookupCount("t"),
        ["'t"] = lookupCount("'t"),
        savage = lookupCount("savage"),
    }
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:refreshOverlay(true)
    D.flush()

    local occurrence = contractionOccurrence()
    local fragments = fragmentsFor(occurrence)
    local automatic = automaticCandidates(occurrence)
    local candidates = assertNoFragmentCandidates(occurrence, fragments, automatic)
    local control = assertLegitimateControl(occurrence, automatic)
    local painted = assertNoFragmentPaint(occurrence, fragments)
    assertLookupCounts(before)

    D.screenshot("alice-contraction-no-fragment-hint")
    logger.info("LEXIREAD REGRESSION ALICE CONTRACTION", occurrence.text,
        "control", control.hint, "automatic", #automatic,
        "fragments", #fragments)

    return {
        case = "alice-curly-contraction",
        occurrence = "won’t she be savage",
        contraction = occurrence.text,
        native_page = occurrence.page,
        assertion = "no automatic candidate or paint attached to this occurrence's native fragments",
        whole_contraction_hint_allowed = true,
        native_fragments = fragments,
        automatic_candidates = candidates,
        painted_automatic = painted,
        adjacent_control = control,
        lookup_counts = before,
        screenshot = screenshotPath("alice-contraction-no-fragment-hint"),
    }
end

local function runAlice()
    local may = runAliceMay()
    local contraction = runAliceContraction()
    contraction.may_case = may
    return contraction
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