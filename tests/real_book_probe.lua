-- Run as a KOReader user patch. Set LEXIREAD_REAL_BOOK_MODE=target.
-- The TSV is the authoritative target list; source_present must be 1.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "target" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local UIManager = require("ui/uimanager")
local logger = require("logger")

local targets = D.readTargets()
assert(#targets > 0, "No targets for " .. D.book)
local target_filter = os.getenv("LEXIREAD_REAL_BOOK_TARGET")
if target_filter == "" then target_filter = nil end
local report = { book = D.book, mode = "target", targets = {}, passed = 0 }
local results = {}

local function paintAndTap(word, before_count, mandatory)
    local item, hit, box, where = D.findPaintedOccurrence(word)
    if not item then
        for _, attempt in ipairs(hit or {}) do
            logger.warn("LEXIREAD REAL BOOK ATTEMPT", word,
                attempt.page, attempt.position, attempt.miss, attempt.start)
        end
        if mandatory then
            error("Mandatory target automatic hint did not paint on any exact occurrence: " .. word
                .. " attempts=" .. tostring(hit and #hit or 0))
        end
        logger.info("LEXIREAD REAL BOOK AUTO MISS", word,
            "optional layout miss", "attempts", hit and #hit or 0)
        return nil, hit
    end
    assert(item.auto == true, "The painted target was not automatic: " .. word)
    assert((item.word.text or ""):lower() == word,
        "Painted token is not the target: " .. word)
    assert(item.word.pos0 and item.word.pos1 and item.word.boxes and item.word.boxes[1],
        "Painted target has no exact native token geometry: " .. word)
    logger.info("LEXIREAD REAL BOOK OCCURRENCE", word, item.word.pos0, item.word.pos1,
        "page", where.page, "position", where.position)
    D.refreshStore()
    local expected = D.plugin:autoHintFor(word)
    assert(expected and item.hint_text == expected,
        "Painted gloss does not match the resolver: " .. word)
    local after = D.store:getWord(word)
    assert((after and after.lookup_count or 0) == before_count,
        "Painting an automatic hint changed the lookup count: " .. word)
    D.screenshot(string.format("target-auto-%s-%02d", word, #results + 1))
    local previous = D.tapItem(item)
    local popup = D.popupFor(word, previous)
    D.assertPopupSource(popup, "en-en", word)
    D.refreshStore()
    after = D.store:getWord(word)
    assert(after and after.lookup_count == before_count + 1,
        "Automatic hint tap did not add exactly one lookup: " .. word)
    D.screenshot(string.format("target-auto-tap-%s-%02d", word, #results + 1))
    popup:onClose()
    D.ui.highlight:clear()
    D.closeToReader()
    return item, where
end


local function autoCase(entry)
    local word = entry.word
    D.waitReader(15)
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    D.refreshStore()
    local labels = D.plugin:wordLabelHandle():lookup(word)
    assert(labels, "Target has no label row: " .. word)
    local target_band = labels.band
    local before = D.store:getWord(word)
    local before_count = before and before.lookup_count or 0
    local low_band = target_band < D.min_band
    if low_band then
        -- First prove the default threshold does not paint this target.
        D.plugin:changeSetting("auto_hint_min_band", D.min_band)
        D.plugin:refreshOverlay(true)
        D.waitReader(10)
        local hit = D.findTarget(word)
        D.gotoTarget(hit)
        local item = D.waitForRendered(word, true, 0.5)
        assert(not item, "Below-threshold target was painted: " .. word)
        assert(D.plugin.auto_hints and D.plugin.auto_hints.lookup(word) == nil,
            "Below-threshold target remained auto-eligible: " .. word)
        local after = D.store:getWord(word)
        assert((after and after.lookup_count or 0) == before_count,
            "Below-threshold target changed the lookup count: " .. word)
        logger.info("LEXIREAD REAL BOOK BELOW THRESHOLD", word, target_band,
            D.min_band, "not painted")
        -- Then lower to the target's own band and exercise the real
        -- auto hint/tap path. This keeps low-band gloss coverage without
        -- weakening the default-threshold false-paint assertion above.
        D.plugin:changeSetting("auto_hint_min_band", target_band)
    else
        D.plugin:changeSetting("auto_hint_min_band", D.min_band)
    end
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:changeSetting("auto_line_density", 2)
    local item, where = paintAndTap(word, before_count, entry.mandatory)
    if low_band then
        D.plugin:changeSetting("auto_hint_min_band", D.min_band)
        D.plugin:refreshOverlay(true)
        D.waitReader(10)
    end
    if not item then
        return {
            word = word, band = labels.band, specialist = labels.specialist,
            canonical = labels.canonical,
            min_band_used = low_band and target_band or D.min_band,
            occurrence_attempts = where,
            below_threshold = low_band or nil,
            default_threshold = low_band and D.min_band or nil,
            default_auto = low_band and "not_painted" or nil,
            font_size = D.font_size, line_spacing = D.line_spacing,
            auto = "missed", tap = "not_applicable",
            missed = "layout",
        }
    end
    return {
        word = word, page = where.page,
        band = labels.band, specialist = labels.specialist,
        canonical = labels.canonical, hint = item.hint_text,
        min_band_used = low_band and target_band or D.min_band,
        hint_position = where.position,
        occurrence_attempts = where.attempts,
        below_threshold = low_band or nil,
        default_threshold = low_band and D.min_band or nil,
        default_auto = low_band and "not_painted" or nil,
        font_size = D.font_size, line_spacing = D.line_spacing,
        auto = "pass", tap = "pass", source = "en-en",
    }
end

local function manualCase(entry)
    local word = entry.word
    D.waitReader(15)
    D.plugin:changeSetting("auto_hints", 0)
    D.plugin:changeSetting("lookup_threshold", 1)
    local enabled = D.ui.dictionary and D.ui.dictionary.enabled_dict_names or {}
    logger.info("LEXIREAD REAL BOOK DICTIONARIES", table.concat(enabled, ","))
    -- The lookup still opens the real StarDict source. Hint text for the
    -- manual path comes from the bundled glossary, which is deterministic
    -- and exercises the shipped hint DB independently of dictionary order.
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    assert(D.plugin:hintDictionary() == "lexiread-hints",
        "Use the bundled hint source for the manual path")
    D.refreshStore()
    assert(D.plugin:hintFor(word), "The bundled glossary has no hint for " .. word)
    D.plugin:changeSetting("overlay_underline", 1)
    D.plugin:changeSetting("auto_hint_min_band", D.min_band)
    D.plugin:changeSetting("auto_line_density", 2)
    D.plugin:changeSetting("overlay_enabled", 1)
    D.plugin:changeSetting("overlay_hints", 1)
    D.setHintPosition(tonumber(os.getenv("LEXIREAD_REAL_BOOK_HINT_POSITION")) or 1)
    local hit, box = D.showTarget(word)
    local pos = D.center(box)
    pos.x, pos.y = pos.x + D.ui.view.state.offset.x, pos.y + D.ui.view.state.offset.y
    local previous = D.ui.dictionary.dict_window
    assert(D.ui.highlight:onHold(nil, { ges = "hold", pos = pos }),
        "The reader did not select " .. word)
    assert(D.ui.highlight.selected_text
        and D.ui.dictionary:cleanSelection(D.ui.highlight.selected_text.text, false):lower() == word,
        "The reader selected a different word than " .. word)
    D.ui.highlight:onHoldRelease()
    local popup = D.waitFor("manual lookup popup for " .. word, 8, function()
        local candidate = D.ui.dictionary.dict_window
        if candidate and candidate ~= previous
            and UIManager:getTopmostVisibleWidget() == candidate then return candidate end
    end)
    D.assertPopupSource(popup, D.dictionary, word)
    D.refreshStore()
    assert(D.store:getWord(word) and D.store:getWord(word).lookup_count == 1,
        "Manual lookup was not counted: " .. word)
    popup:onClose()
    D.ui.highlight:clear()
    D.flush()
    local manual_row = D.store:getWord(word)
    logger.info("LEXIREAD REAL BOOK MANUAL STATE", word,
        manual_row and manual_row.lookup_count, D.plugin.threshold,
        D.store:getSetting("lookup_threshold"), D.plugin.overlay.enabled,
        tostring(D.plugin.overlay.eligible[word]), tostring(D.plugin:hintFor(word)))
    local item, attempts
    for _, found in ipairs(D.findTargets(word)) do
        for _, position in ipairs({ 1, 2 }) do
            D.setHintPosition(position)
            D.gotoTarget(found.hit)
            local candidate = D.waitForRendered(word, true, 0.5)
            if candidate and candidate.auto == false then
                item = candidate
                break
            end
            attempts = attempts or {}
            attempts[#attempts + 1] = {
                page = D.ui.document:getCurrentPage(true),
                position = position,
                start = found.hit.start,
            }
        end
        if item then break end
    end
    if not item then
        error("Manual hint did not paint on any exact occurrence: " .. word
            .. " attempts=" .. tostring(attempts and #attempts or 0))
    end
    assert(item and not item.auto and item.hint_box, "Manual hint did not paint for " .. word)
    D.screenshot(string.format("target-manual-%s-%02d", word, #results + 1))
    D.refreshStore()
    local count = D.store:getWord(word).lookup_count
    previous = D.tapItem(item)
    popup = D.popupFor(word, previous)
    D.assertPopupSource(popup, D.dictionary, word)
    D.refreshStore()
    assert(D.store:getWord(word).lookup_count == count + 1,
        "Manual hint tap did not add exactly one lookup: " .. word)
    D.screenshot(string.format("target-manual-tap-%s-%02d", word, #results + 1))
    popup:onClose()
    D.ui.highlight:clear()
    D.closeToReader()
    return { word = word, page = D.ui.document:getCurrentPage(true),
        manual = "pass", tap = "pass", source = D.dictionary,
        hint = item.hint_text, hint_position = D.plugin:setting("hint_position"),
        font_size = D.font_size, line_spacing = D.line_spacing,
        occurrence_attempts = attempts }
end

D.run(function()
    D.open()
    for _, entry in ipairs(targets) do
        if not target_filter or entry.word == target_filter then
            local result
            if D.target_mode == "auto" then
                result = autoCase(entry)
            elseif D.target_mode == "manual" then
                result = manualCase(entry)
            else
                result = autoCase(entry)
                local manual = manualCase(entry)
                for key, value in pairs(manual) do result[key] = value end
            end
            result.status = "pass"
            results[#results + 1] = result
            report.passed = report.passed + 1
            logger.info("LEXIREAD REAL BOOK TARGET PASS", D.book, entry.word,
                D.target_mode, result.page, result.band, result.hint)
        end
    end
    assert(report.passed > 0, "No target ran for " .. D.book)
    report.targets = results
    report.status = "pass"
    D.writeJson(D.output .. "/target-report.json", report)
    logger.info("LEXIREAD REAL BOOK PASS", D.book, "targets", report.passed,
        D.target_mode)
    D.finish("LEXIREAD REAL BOOK PASS", "targets", report.passed, D.target_mode)
end)