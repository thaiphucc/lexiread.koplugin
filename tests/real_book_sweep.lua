-- Run as a KOReader user patch. Set LEXIREAD_REAL_BOOK_MODE=sweep.
-- Visits every page, records automatic hint selection evidence, and fails on
-- false paints, missing page coverage, or a missing mandatory target paint.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "sweep" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local Event = require("ui/event")
local logger = require("logger")

local targets = {}
local target_by_word = {}

local report = {
    book = D.book,
    mode = "sweep",
    min_band = D.min_band,
    pages = {},
    false_paints = {},
    misses = {},
    target_paint = {},
    target_misses = {},
    non_rendered_pages = {},
    page_aliases = {},
    status = "running",
    elapsed_seconds = 0,
}
local seen_targets = {}
local started = os.clock()
local visited, hidden, aliases, last_page = 0, 0, 0, 0

local required_targets = {}
local below_threshold_targets = {}

local function checkpoint()
    report.elapsed_seconds = os.clock() - started
    report.visited = visited
    report.hidden = hidden
    report.aliases = aliases
    report.last_page = last_page
    D.writeJson(D.output .. "/sweep-report.json", report)
end

local function recordTarget(word, page, item)
    if not target_by_word[word] then return end
    local entry = {
        page = page,
        band = item and item.band or nil,
        canonical = item and item.canonical or nil,
        hint = item and item.hint_text or nil,
        painted = item and item.hint_box ~= nil or false,
        auto = item and item.auto or false,
        pos0 = item and item.word and item.word.pos0 or nil,
        pos1 = item and item.word and item.word.pos1 or nil,
    }
    if entry.painted and not seen_targets[word] then
        seen_targets[word] = entry
        report.target_paint[word] = entry
        logger.info("LEXIREAD REAL BOOK SWEEP TARGET", D.book, word, page,
            entry.band, entry.hint)
    end
end

D.run(function()
    targets = D.readTargets()
    for _, entry in ipairs(targets) do target_by_word[entry.word] = entry end
    D.open()
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("auto_hint_min_band", D.min_band)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:changeSetting("auto_line_density", 2)
    D.plugin:changeSetting("overlay_underline", 1)
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    D.plugin:changeSetting("overlay_enabled", 1)
    D.plugin:changeSetting("overlay_hints", 1)
    D.flush()
    for _, entry in ipairs(targets) do
        D.refreshReader()
        local labels = D.plugin:wordLabelHandle():lookup(entry.word)
        if entry.mandatory then
            assert(labels, "Mandatory target has no label row: " .. entry.word)
            required_targets[entry.word] = true
        elseif labels and labels.band < D.min_band then
            below_threshold_targets[entry.word] = labels.band
        end
    end
    local total = D.assertFullPagination():getPageCount(true)
    assert(total > 0, "Book has no pages")
    local walk_layout = D.currentLayout()
    report.walk_layout = walk_layout
    report.initial_page_count = total
    report.page_count = total
    local covered, page_starts = {}, {}
    local function pageStart(page)
        local document = D.ui.document
        if document.hide_nonlinear_flows then
            return document._document:getPageXPointer(page, true)
        end
        return document:getPageXPointer(page)
    end
    local function hasVisibleWords(xpointer)
        if not xpointer or xpointer == "" then return false end
        local document = D.ui.document
        if not document:isXPointerInCurrentPage(xpointer) then return false end
        local start = document:getPrevVisibleWordStart(xpointer) or xpointer
        local finish = document:getNextVisibleWordEnd(start)
        if not finish then return false end
        local boxes = document:getScreenBoxesFromPositions(start, finish, true)
        return boxes and boxes[1] ~= nil
    end
    local function gotoPage(page)
        if D.ui.rolling and D.ui.document then
            D.ui.rolling:onGotoPage(page)
        else
            -- ReaderRolling can be torn down by repeated rapid navigation.
            -- Use the live document and emit the same page-update event.
            assert(D.ui.document and D.ui.document.gotoPage,
                "No live document page navigation API")
            D.ui.document:gotoPage(page)
            D.ui:handleEvent(Event:new("PageUpdate", D.ui.document:getCurrentPage(true)))
        end
        D.flush()
        D.refreshReader()
        return D.ui.document and D.ui.document:getCurrentPage(true)
    end
    local function gotoXPointer(xpointer)
        if D.ui.rolling and D.ui.document then
            D.ui.rolling:onGotoXPointer(xpointer)
        else
            assert(D.ui.document, "Reader document disappeared")
            D.ui.document:gotoXPointer(xpointer)
            D.ui:handleEvent(Event:new("PageUpdate", D.ui.document:getCurrentPage(true)))
        end
        D.flush()
        D.refreshReader()
        return D.ui.document and D.ui.document:getCurrentPage(true)
    end
    local reloads = 0
    local page = 1
    while page <= total do
        report.current_page = page
        D.refreshReader()
        local ok, current = pcall(gotoPage, page)
        if not ok or not D.ui.document then
            -- CRE may seamlessly reload a document after style/line-spacing
            -- changes. Reacquire the live ReaderUI and continue from the same
            -- page; this is not a coverage skip.
            reloads = reloads + 1
            report.reloads = reloads
            local waited = 0
            while waited < 150 do
                local live = ReaderUI.instance
                if live and live.document and UIManager:getTopmostVisibleWidget() == live then
                    D.ui = live
                    D.plugin = live.lexiread
                    D.overlay = D.plugin and D.plugin.overlay
                    D.store = D.plugin and D.plugin:database()
                    if D.ui.document and D.ui.rolling then break end
                end
                coroutine.yield(0.1)
                waited = waited + 1
            end
            assert(D.ui.document and D.ui.rolling,
                "Reader document did not recover at page " .. page)
            D.assertFullPagination()
            D.flush()
            current = gotoPage(page)
        end
        assert(D.ui.document, "Reader document disappeared before page " .. page)
        local first = pageStart(page)
        page_starts[page] = first
        if current ~= page then
            local native = D.ui.document:getPageXPointer(page)
            assert(native and native ~= "", "No XPointer fallback for page " .. page)
            current = gotoXPointer(native)
            if current ~= page then
                current = gotoPage(page)
            end
        end
        local visible_alias = current ~= page and hasVisibleWords(first)
        if visible_alias then
            -- CRE can normalize a structural page to the visible page that
            -- actually contains its XPointer. Cover it only when that content
            -- is on screen; never count a skipped page as rendered.
            aliases = aliases + 1
            report.page_aliases[page] = current
            last_page = page
            logger.info("LEXIREAD REAL BOOK SWEEP ALIAS", D.book, page,
                "visible", current)
        elseif current ~= page then
            local document = D.ui.document
            local is_hidden = document:hasHiddenFlows() and document:getPageFlow(page) > 0
            report.non_rendered_pages[#report.non_rendered_pages + 1] = {
                page = page, visible_page = current, xpointer = first,
                reason = is_hidden and "nonlinear flow hidden by reader" or "page not reached",
            }
            assert(is_hidden, "Could not reach visible page " .. page)
            hidden = hidden + 1
            last_page = page
            logger.info("LEXIREAD REAL BOOK SWEEP HIDDEN", D.book, page,
                "visible", current)
        else
            assert(D.ui.view.view_mode == "page", "Page mode changed during sweep")
            assert(D.ui.document:getVisiblePageCount() == 1, "Spread mode appeared during sweep")
            assert(UIManager:getTopmostVisibleWidget() == D.ui, "A dialog blocked page " .. page)
            D.plugin:invalidatePage()
            local page_cache = D.waitFor("overlay page " .. page, 5, function()
                D.flush()
                local overlay = D.overlay
                local document = D.ui.document
                local live_page = document:getCurrentPage(true)
                local cache = overlay.page
                if live_page == page and cache and cache.number == page and cache.stats
                    and cache.pos == document:getCurrentPos() and overlay.rendered and not overlay.failed then
                    report.overlay_wait = nil
                    return cache
                end
                report.overlay_wait = {
                    page = page, visible_page = live_page, xpointer = first,
                    next_xpointer = page < total and pageStart(page + 1) or nil,
                    cache_page = cache and cache.number or nil,
                    partial_rendering = document:isPartialRerenderingEnabled(),
                    paint_failed = overlay.failed == true,
                    paint_attempted = overlay.rendered ~= nil,
                }
                assert(not overlay.failed, "Word Wise paint failed on page " .. page)
            end)
            local stats = page_cache.stats
            local rendered = D.overlay.rendered
            local automatic = 0
            for _, item in ipairs(rendered) do
                if item.auto then
                    automatic = automatic + 1
                    assert(item.hint_box, "Automatic item has no painted hint")
                    assert(item.word and item.word.key, "Automatic item has no surface")
                    local record = D.plugin.auto_hints and D.plugin.auto_hints.lookup(item.word.key)
                    if not record then
                        report.false_paints[#report.false_paints + 1] = {
                            page = page, key = item.word.key, reason = "no auto_hints record",
                        }
                    end
                    if record and record.band < D.min_band then
                        report.false_paints[#report.false_paints + 1] = {
                            page = page, key = item.word.key, band = record.band,
                            reason = "below min band",
                        }
                    end
                    local gloss = record and D.plugin.auto_hints.hint(record.key, record.canonical)
                    if not gloss or gloss == "" or gloss ~= item.hint_text then
                        report.false_paints[#report.false_paints + 1] = {
                            page = page, key = item.word.key,
                            reason = "painted gloss does not match resolver",
                            painted = item.hint_text, resolved = gloss,
                        }
                    end
                    recordTarget(item.word.key, page, item)
                end
            end
            for _, miss in ipairs(stats.misses or {}) do
                if miss.reason ~= "selected" and miss.reason ~= "spacing"
                    and miss.reason ~= "line_density" and miss.reason ~= "fit" then
                    report.misses[#report.misses + 1] = {
                        page = page, key = miss.key, reason = miss.reason,
                    }
                end
            end
            visited = visited + 1
            covered[page] = true
            last_page = page
            if page == 1 or page == total or page % 25 == 0 then
                report.pages[#report.pages + 1] = {
                    page = page, scanned = stats.scanned,
                    eligible = stats.eligible, selected = stats.selected,
                    painted = automatic, misses = #(stats.misses or {}),
                }
                logger.info("LEXIREAD REAL BOOK SWEEP PAGE", D.book, page, total,
                    "scanned", stats.scanned, "eligible", stats.eligible,
                    "selected", stats.selected, "painted", automatic)
            end
        end
        if page % 50 == 0 then
            checkpoint()
            coroutine.yield(0)
        end
        if page == total then
            local document = D.assertFullPagination()
            local last_visible = document:hasHiddenFlows() and document:getLastLinearPage() or page
            if document:getCurrentPage(true) ~= last_visible then
                assert(gotoPage(last_visible) == last_visible, "Could not render the last visible page")
            end
            local after = gotoPage(page + 1)
            D.waitReader(5)
            local count = D.assertFullPagination():getPageCount(true)
            report.end_check = {
                attempted_page = page + 1, landed_page = after,
                last_visible_page = last_visible, page_count = count,
            }
            assert(count >= total, "Page count shrank during the sweep")
            if count > total then
                for previously_walked = 1, total do
                    assert(pageStart(previously_walked) == page_starts[previously_walked],
                        "Page start moved during the sweep at page " .. previously_walked)
                end
                logger.info("LEXIREAD REAL BOOK SWEEP GROWTH", D.book, total, count)
                total = count
                report.page_count = total
            else
                assert(after == last_visible and D.ui.document:getCurrentPage(true) == last_visible,
                    "The page after the reported end did not stay at the last visible page")
            end
        end
        page = page + 1
    end
    report.current_page = nil
    checkpoint()
    for alias, visible_page in pairs(report.page_aliases) do
        assert(covered[visible_page], "Alias " .. alias .. " points to an unchecked page " .. visible_page)
    end
    assert(visited + hidden + aliases == total, "Did not account for every page")
    assert(last_page == total, "Did not reach the final page")
    assert(#report.false_paints == 0, "False automatic paints detected")
    report.target_fallbacks = {}
    local fallback_layouts = { 22, 24, 26, 28, 30, 32, 36 }
    if D.font_size then fallback_layouts = { D.font_size } end
    local fallback_layout_changed = false
    for word in pairs(required_targets) do
        if not seen_targets[word] then
            -- The ordinary page walk may rank a target out at every
            -- occurrence, or the default layout may not leave room for its
            -- hint. Verify the mandatory target at its own band on both hint
            -- sides across supported layouts. This does not change
            -- false-paint accounting: it must still paint as a genuine
            -- automatic hint. Failed layouts remain in the report.
            D.refreshReader()
            local labels = D.plugin:wordLabelHandle():lookup(word)
            D.plugin:changeSetting("auto_hints", 1)
            D.plugin:changeSetting("auto_hint_include_specialist", 1)
            D.plugin:changeSetting("auto_line_density", 2)
            D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
            if labels.band < D.min_band then
                D.plugin:changeSetting("auto_hint_min_band", D.min_band)
                D.plugin:refreshOverlay(true)
                D.waitReader(10)
                local hit = D.findTarget(word)
                D.gotoTarget(hit)
                assert(not D.waitForRendered(word, true, 0.5),
                    "Below-threshold mandatory target painted at default: " .. word)
                assert(D.plugin.auto_hints and D.plugin.auto_hints.lookup(word) == nil,
                    "Below-threshold mandatory target remained auto-eligible: " .. word)
                logger.info("LEXIREAD REAL BOOK SWEEP BELOW THRESHOLD", word,
                    labels.band, D.min_band, "not painted")
            end
            D.plugin:changeSetting("auto_hint_min_band", labels.band)
            local current = D.currentLayout()
            local attempts_all = {}
            local found, found_where = nil, nil
            for _, font_size in ipairs(fallback_layouts) do
                fallback_layout_changed = true
                D.setLayout(font_size, current.line_spacing)
                local item, hit, box, where = D.findPaintedOccurrence(word)
                local attempts = item and where.attempts or hit or {}
                for _, attempt in ipairs(attempts) do
                    attempt.font_size = font_size
                    attempts_all[#attempts_all + 1] = attempt
                end
                if item then
                    found, found_where = item, where
                    found.font_size = font_size
                    break
                end
            end
            if found then
                seen_targets[word] = {
                    page = found_where.page, position = found_where.position,
                    band = found.band, canonical = found.canonical,
                    hint = found.hint_text, painted = true,
                    auto = true, fallback = true,
                    font_size = found.font_size,
                    line_spacing = current.line_spacing,
                }
                report.target_paint[word] = seen_targets[word]
                report.target_fallbacks[word] = {
                    page = found_where.page, position = found_where.position,
                    font_size = found.font_size,
                    line_spacing = current.line_spacing,
                    attempts = attempts_all,
                }
                logger.info("LEXIREAD REAL BOOK SWEEP TARGET FALLBACK", D.book,
                    word, found_where.page, found_where.position,
                    "font", found.font_size)
            else
                report.target_fallbacks[word] = {
                    font_size = current.font_size,
                    line_spacing = current.line_spacing,
                    attempts = attempts_all,
                }
                report.target_misses[#report.target_misses + 1] = word
            end
        end
    end
    if fallback_layout_changed then
        D.setLayout(walk_layout.font_size, walk_layout.line_spacing)
    end
    local final_page_count = D.assertFullPagination():getPageCount(true)
    report.final_page_count = final_page_count
    report.final_layout = D.currentLayout()
    report.below_threshold_targets = below_threshold_targets
    checkpoint()
    assert(final_page_count == total,
        "Page count after fallback differs from the walked page count: "
            .. tostring(total) .. " -> " .. tostring(final_page_count))
    report.status = #report.target_misses == 0 and "pass" or "target_miss"
    checkpoint()
    assert(#report.target_misses == 0,
        "Mandatory targets did not paint: " .. table.concat(report.target_misses, ", "))
    logger.info("LEXIREAD REAL BOOK SWEEP PASS", D.book,
        "pages", visited, "targets", #targets,
        "false_painted", #report.false_paints,
        "seconds", string.format("%.2f", report.elapsed_seconds))
    D.finish("LEXIREAD REAL BOOK SWEEP PASS", "pages", visited,
        "targets", #targets, "false_painted", 0)
end, function(err)
    if report.status == "running" then report.status = "fail" end
    report.failure = err
    checkpoint()
end)
