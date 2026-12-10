-- Shared native real-book probe. The caller installs this file as a KOReader
-- user patch and loads one of the thin entry points in this directory.
local Device = require("device")
local Event = require("ui/event")
local Geom = require("ui/geometry")
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")

local D = {}
D.mode = assert(os.getenv("LEXIREAD_REAL_BOOK_MODE"), "Set LEXIREAD_REAL_BOOK_MODE")
D.book = assert(os.getenv("LEXIREAD_REAL_BOOK_NAME"), "Set LEXIREAD_REAL_BOOK_NAME")
D.output = assert(os.getenv("LEXIREAD_REAL_BOOK_OUTPUT"), "Set LEXIREAD_REAL_BOOK_OUTPUT")
D.dictionary = os.getenv("LEXIREAD_NATIVE_PROBE_DICT") or "en-en"
D.screenshot_dir = os.getenv("LEXIREAD_NATIVE_SCREENSHOTS")
D.target = os.getenv("LEXIREAD_REAL_BOOK_WORD")
D.tsv = os.getenv("LEXIREAD_REAL_BOOK_TSV")
D.min_band = tonumber(os.getenv("LEXIREAD_REAL_BOOK_AUTO_MIN_BAND")) or 5
D.target_mode = os.getenv("LEXIREAD_REAL_BOOK_TARGET_MODE") or "both"
D.font_size = tonumber(os.getenv("LEXIREAD_REAL_BOOK_FONT_SIZE"))
D.line_spacing = tonumber(os.getenv("LEXIREAD_REAL_BOOK_LINE_SPACING"))

function D.readTargets()
    local path = assert(D.tsv, "Set LEXIREAD_REAL_BOOK_TSV")
    local rows, seen = {}, {}
    for line in io.lines(path) do
        if line ~= "" and not line:match("^book\t") then
            line = line:gsub("\r$", "")
            local book, word, context, classification, source_present = line:match("^([^\t]+)\t([^\t]+)\t([^\t]*)\t([^\t]+)\t([^\t]+)")
            if not book then error("Malformed real-book target row: " .. line) end
            if book == D.book then
                assert(source_present == "1", "Missing source evidence for " .. book .. "/" .. word)
                local key = word:lower()
                assert(not seen[key], "Duplicate target in TSV: " .. key)
                seen[key] = true
                rows[#rows + 1] = {
                    word = key, context = context,
                    classification = classification,
                    mandatory = classification == "mandatory",
                }
            end
        end
    end
    return rows
end

function D.screenshot(name)
    if not D.screenshot_dir or D.screenshot_dir == "" then return end
    local path = D.screenshot_dir .. "/" .. name .. ".png"
    UIManager:forceRePaint()
    Device.screen:shot(path)
    local file = assert(io.open(path, "rb"))
    local header = file:read(8)
    file:close()
    assert(header == "\137PNG\r\n\26\n", "Could not capture screenshot: " .. path)
end

function D.waitFor(description, seconds, check)
    for _ = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    error("Timed out waiting for " .. description)
end

function D.visibleWidget()
    local top = UIManager:getTopmostVisibleWidget()
    if not top then return "none" end
    return tostring(top.name or top.lookupword or top.title or top.text or top)
end

function D.center(box)
    return Geom:new{ x = box.x + math.floor(box.w / 2), y = box.y + math.floor(box.h / 2) }
end

function D.flush()
    UIManager:setDirty(D.ui.dialog, "ui")
    UIManager:forceRePaint()
end

function D.refreshReader()
    local live = ReaderUI.instance
    if live and live.document and UIManager:getTopmostVisibleWidget() == live then
        D.ui = live
        D.plugin = live.lexiread
        D.overlay = D.plugin and D.plugin.overlay
        D.store = D.plugin and D.plugin:database()
        return true
    end
    return false
end

function D.waitReader(seconds)
    D.waitFor("live ReaderUI", seconds or 20, function()
        if D.refreshReader() then return true end
        local top = UIManager:getTopmostVisibleWidget()
        if top and top ~= D.ui then
            pcall(function() UIManager:close(top) end)
        end
        coroutine.yield(0.1)
    end)
    return D
end

function D.refreshStore()
    D.waitReader(5)
    D.store = assert(D.plugin:database())
    return D.store
end

function D.closeToReader()
    for _ = 1, 8 do
        local top = UIManager:getTopmostVisibleWidget()
        if not top or top == D.ui then break end
        pcall(function() UIManager:close(top) end)
        D.flush()
    end
    assert(UIManager:getTopmostVisibleWidget() == D.ui, "Reader did not return to the page")
end

function D.findTargets(word, min_page, max_page)
    local document = D.ui.document
    local last_page = max_page or document:getPageCount(true)
    local results = {}
    for _, hit in ipairs(document:findAllText(word, true, 0, 1000, false, 0x00FF) or {}) do
        local page = document:getPageFromXPointer(hit.start)
        if page and page >= (min_page or 1) and page <= last_page then
            -- findAllText can match a prefix of a longer token. Use the native
            -- visible-word end and require the complete selected token.
            local finish = document:getNextVisibleWordEnd(hit.start)
            local selected = finish and document:getTextFromXPointers(hit.start, finish, false)
            if finish and document:compareXPointers(hit.start, finish) == 1
                and (selected or ""):lower() == word then
                results[#results + 1] = {
                    hit = { start = hit.start, ["end"] = finish }, page = page,
                }
            end
        end
    end
    return results
end

function D.findTarget(word, min_page, max_page)
    local hits = D.findTargets(word, min_page, max_page)
    if #hits == 0 then error("Exact target is missing from the real book: " .. word) end
    return hits[1].hit, hits[1].page
end

function D.gotoTarget(hit)
    D.waitReader(10)
    D.ui.rolling:onGotoXPointer(hit.start)
    D.flush()
    D.waitReader(10)
    local boxes = D.ui.document:getScreenBoxesFromPositions(hit.start, hit["end"], true)
    assert(boxes and boxes[1], "Target has no visible selection box")
    local area = D.ui.view.visible_area
    for index, box in ipairs(boxes) do
        logger.info("LEXIREAD REAL BOOK TARGET BOX", index, hit.start, box.x, box.y,
            box.w, box.h, area.w, area.h, #boxes)
    end
    return boxes[1], D.ui.document:getCurrentPage(true)
end

function D.setHintPosition(position)
    D.waitReader(10)
    D.plugin:changeSetting("hint_position", position)
    D.plugin:refreshOverlay(true)
    D.flush()
end

function D.waitForRendered(word, want_hint, seconds)
    local waited = 0
    local found
    pcall(function()
        found = D.waitFor("rendered item for " .. word, seconds or 8, function()
            if not D.refreshReader() then return end
            D.flush()
            for _, item in ipairs(D.overlay.rendered or {}) do
                if item.word.key == word and (not want_hint or item.hint_box) then
                    return item
                end
            end
            waited = waited + 1
            if waited % 20 == 1 then
                local stats = D.overlay.page and D.overlay.page.stats
                logger.warn("LEXIREAD REAL BOOK RENDER WAIT", word,
                    "page", D.ui.document:getCurrentPage(true),
                    "position", D.plugin:setting("hint_position"),
                    "stats", stats and stats.scanned, stats and stats.eligible,
                    stats and stats.selected, stats and #stats.misses,
                    "rendered", D.overlay.rendered and #D.overlay.rendered)
                for _, item in ipairs(D.overlay.rendered or {}) do
                    logger.warn("LEXIREAD REAL BOOK RENDERED ITEM", item.word.key,
                        item.word.text, item.hint_box ~= nil, item.hint_text)
                end
            end
        end)
    end)
    return found
end

function D.findPaintedOccurrence(word, min_page, max_page)
    local attempts = {}
    D.waitReader(15)
    local found_targets = D.findTargets(word, min_page, max_page)
    for _, found in ipairs(found_targets) do
        for _, position in ipairs({ 1, 2 }) do
            D.waitReader(15)
            D.setHintPosition(position)
            local box = D.gotoTarget(found.hit)
            D.flush()
            local item = D.waitForRendered(word, true, 0.5)
            local live = D.waitReader(15)
            if item and live then
                return item, found.hit, box, {
                    page = D.ui.document:getCurrentPage(true),
                    position = position,
                    attempts = attempts,
                }
            end
            local stats = D.overlay and D.overlay.page and D.overlay.page.stats
            local target_miss
            for _, miss in ipairs(stats and stats.misses or {}) do
                if miss.key == word then target_miss = miss.reason end
            end
            attempts[#attempts + 1] = {
                page = D.ui and D.ui.document and D.ui.document:getCurrentPage(true),
                position = position,
                start = found.hit.start,
                miss = target_miss,
            }
        end
    end
    return nil, attempts
end

function D.showTarget(word, min_page, max_page)
    D.waitReader(15)
    local hit, page = D.findTarget(word, min_page, max_page)
    D.last_hit = hit
    local box, current = D.gotoTarget(hit)
    return hit, box, current
end

function D.renderedFor(overlay, word, want_hint)
    assert(not overlay.failed, "Word Wise paint failed; see the KOReader log")
    for _, item in ipairs(overlay.rendered or {}) do
        if item.word.key == word and (not want_hint or item.hint_box) then return item end
    end
end

function D.waitForHint(overlay, word, seconds)
    local waited = 0
    return D.waitFor("automatic hint for " .. word, seconds or 8, function()
        D.flush()
        local item = D.renderedFor(overlay, word, true)
        if item then return item end
        waited = waited + 1
        if waited % 20 == 1 then
            local page = overlay.page
            local stats = page and page.stats
            logger.warn("LEXIREAD REAL BOOK HINT WAIT", word,
                "page", D.ui.document:getCurrentPage(true),
                "settings", D.plugin:autoHintSettings().min_band,
                D.plugin:autoHintSettings().line_density,
                D.plugin:setting("auto_hints"), D.plugin:setting("overlay_hints"),
                D.plugin:setting("hint_dictionary"),
                "auto", D.plugin.auto_hints ~= nil,
                "cache", page and page.number,
                "stats", stats and stats.scanned, stats and stats.eligible,
                stats and stats.selected, stats and #stats.misses,
                "rendered", overlay.rendered and #overlay.rendered)
            if stats then
                for _, miss in ipairs(stats.misses) do
                    logger.warn("LEXIREAD REAL BOOK MISS", word, miss.key,
                        miss.reason, miss.band, miss.canonical, miss.order)
                end
            end
            for _, item in ipairs(overlay.rendered or {}) do
                logger.warn("LEXIREAD REAL BOOK RENDERED", word, item.word.key,
                    item.word.text, item.band, item.hint_text)
            end
            logger.warn("LEXIREAD REAL BOOK TARGET POS", word,
                D.last_hit and D.last_hit.start, D.last_hit and D.last_hit["end"])
        end
    end)
end

function D.popupFor(word, previous)
    return D.waitFor("dictionary popup for " .. word, 15, function()
        local popup = D.ui.dictionary.dict_window
        if popup and popup ~= previous and UIManager:getTopmostVisibleWidget() == popup then
            assert((popup.word or popup.lookupword or ""):lower() == word,
                "Popup lost the selected surface: " .. tostring(popup.word))
            return popup
        end
    end)
end

function D.assertPopupSource(popup, source, word)
    local found = {}
    for _, result in ipairs(popup.results or {}) do
        found[#found + 1] = tostring(result.dict) .. ":"
            .. tostring(result.no_result == true) .. ":"
            .. tostring(type(result.definition) == "string" and #result.definition or 0)
        if result.dict == source and not result.no_result then
            assert(type(result.definition) == "string" and result.definition ~= "",
                "Empty definition for " .. word)
            return true
        end
    end
    error("No dictionary result from " .. source .. " for " .. word
        .. "; results: " .. table.concat(found, ", "))
end

function D.tapItem(item)
    local point = D.center(item.hint_box or item.word.boxes[1])
    local previous = D.ui.dictionary.dict_window
    D.ui.lexiread:onInlineTap({ pos = point, ges = "tap" }, item.word)
    return previous
end

local function writeJson(path, value)
    local json = require("json")
    local file = assert(io.open(path, "wb"))
    file:write(json.encode(value))
    file:write("\n")
    file:close()
end
D.writeJson = writeJson

function D.assertFullPagination()
    local document = assert(D.ui.document, "No live document for pagination")
    assert(not document:isPartialRerenderingEnabled(), "CRE partial rendering is enabled")
    assert(not document:isRerenderingDelayed(), "CRE has not finished rendering the document")
    return document
end

local function disablePartialRerendering()
    local rolling = assert(D.ui.rolling, "The real book must use ReaderRolling")
    local document = D.ui.document
    -- Stopping ReaderRolling's automation alone leaves CRE rendering chapters
    -- on demand. Use the same native switch as KOReader's reader menu.
    rolling.partial_rerendering = false
    rolling:tearDownRerenderingAutomation()
    if document:enablePartialRerendering(false) then
        rolling:onUpdatePos()
    end
    D.assertFullPagination()
end

function D.open()
    if not G_reader_settings:has("color_rendering") then
        G_reader_settings:saveSetting("color_rendering", Device:hasColorScreen())
    end
    local waited = 0
    D.ui = D.waitFor("unobstructed EPUB ReaderUI", 20, function()
        local instance = ReaderUI.instance
        local top = UIManager:getTopmostVisibleWidget()
        if instance and top == instance then return instance end
        if top and top.text and type(top.text) == "string"
            and top.text:find("Documents will be rendered in color", 1, true) then
            pcall(function() UIManager:close(top) end)
        end
        waited = waited + 1
        if waited % 10 == 1 then
            logger.warn("LEXIREAD REAL BOOK STARTUP", "top=" .. tostring(top
                and (top.name or top.title or top.text) or top),
                "reader=" .. tostring(instance),
                "windows=" .. tostring(UIManager._window_stack and #UIManager._window_stack))
            if UIManager._window_stack then
                for i, win in ipairs(UIManager._window_stack) do
                    local widget = win.widget or win
                    logger.warn("LEXIREAD REAL BOOK WINDOW", i,
                        tostring(widget and (widget.name or widget.title or widget.text) or widget))
                end
            end
        end
    end)
    assert(D.ui.document.file:match("%.epub$"), "Open a real EPUB")
    assert(D.ui.view.view_mode == "page", "The real book must open in page mode")
    assert(D.ui.document:getVisiblePageCount() == 1, "Use one visible page")
    D.waitFor("enabled dictionary " .. D.dictionary, 15, function()
        for _, name in ipairs(D.ui.dictionary.enabled_dict_names or {}) do
            if name == D.dictionary then return true end
        end
        return false
    end)
    logger.info("LEXIREAD REAL BOOK DICTIONARY READY", D.dictionary,
        D.ui.dictionary.data_dir, #D.ui.dictionary.enabled_dict_names)
    D.plugin = assert(D.ui.lexiread, "ReaderUI did not load LexiRead")
    D.overlay = assert(D.plugin.overlay, "LexiRead did not register the EPUB overlay")
    D.store = D.plugin:database()
    D.plugin:changeSetting("overlay_enabled", 1)
    D.plugin:changeSetting("overlay_hints", 1)
    D.plugin:changeSetting("overlay_underline", 1)
    D.plugin:changeSetting("hint_position", tonumber(os.getenv("LEXIREAD_REAL_BOOK_HINT_POSITION")) or 1)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:changeSetting("auto_line_density", 2)
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    assert(D.plugin:hintDictionary() == "lexiread-hints", "Use the bundled gloss source")
    assert(D.plugin:wordLabelsAvailable(), "Word labels must be available")
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("auto_hint_min_band", D.min_band)
    disablePartialRerendering()
    if D.font_size or D.line_spacing then
        D.setLayout(D.font_size, D.line_spacing)
    end
    return D
end

function D.setLayout(font_size, line_spacing)
    D.waitReader(15)
    disablePartialRerendering()
    local font = assert(D.ui.font, "Reader has no font settings")
    local layout = D.currentLayout()
    if font_size and font_size ~= layout.font_size then
        font:onSetFontSize(font_size)
    end
    if line_spacing and line_spacing ~= layout.line_spacing then
        font:onSetLineSpace(line_spacing)
    end
    D.flush()
    D.waitReader(15)
    D.assertFullPagination()
    local applied = D.currentLayout()
    assert(not font_size or applied.font_size == font_size, "Font size did not apply")
    assert(not line_spacing or applied.line_spacing == line_spacing, "Line spacing did not apply")
    D.plugin:refreshOverlay(true)
    D.flush()
end

function D.currentLayout()
    local font = D.ui and D.ui.font
    local settings = font and font.configurable
    return {
        font_size = settings and settings.font_size or nil,
        line_spacing = settings and settings.line_spacing or nil,
    }
end

function D.finish(marker, ...)
    logger.info(marker, D.book, ...)
    UIManager:quit(0)
end

function D.fail(err)
    logger.err("LEXIREAD REAL BOOK FAIL", D.book, D.mode,
        debug.traceback(tostring(err)))
    pcall(D.screenshot, "00-failure")
    UIManager:quit(1)
end

function D.run(task, recordFailure)
    local co = coroutine.create(function()
        local ok, err = xpcall(task, debug.traceback)
        if not ok then
            if recordFailure then
                local recorded, failure = pcall(recordFailure, err)
                if not recorded then
                    logger.err("Could not write real-book failure report", failure)
                end
            end
            D.fail(err)
        end
    end)
    local function step()
        local ok, delay = coroutine.resume(co)
        if not ok then
            D.fail(debug.traceback(co, tostring(delay)))
        elseif coroutine.status(co) == "dead" then
            return
        else
            UIManager:scheduleIn(delay or 0.1, step)
        end
    end
    UIManager:scheduleIn(0.2, step)
end

return D
