-- V2 baseline-painted occurrence producer. Observation only: never changes
-- word selection, painted hints or lookup counts. Run as a KOReader user patch
-- with LEXIREAD_REAL_BOOK_MODE=wsd-capture-v2. Real output is private.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "wsd-capture-v2" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local Event = require("ui/event")
local logger = require("logger")
local Lookup

local function readJson(path)
    local file = assert(io.open(path, "rb"))
    local content = assert(file:read("*a"))
    file:close()
    return require("json").decode(content)
end

local function clean(value)
    if type(value) ~= "string" then return "" end
    return (value:gsub("\194\160", " "):gsub("%s+", " "):gsub("^ ", ""):gsub(" $", ""))
end

local config_path = os.getenv("LEXIREAD_WSD_STUDY_CONFIG")
local study_config = {}
if config_path and config_path ~= "" then
    study_config = readJson(config_path)
    assert(type(study_config) == "table", "Invalid v2 study config")
end
local capture_config = type(study_config.capture) == "table" and study_config.capture or {}
local phase = tonumber(os.getenv("LEXIREAD_WSD_CAPTURE_PHASE"))
    or tonumber(capture_config.phase) or tonumber(study_config.phase) or 1
local mode_label = os.getenv("LEXIREAD_WSD_CAPTURE_MODE_LABEL")
    or capture_config.mode or capture_config.stratum or "representative"
local capture_role = os.getenv("LEXIREAD_WSD_CAPTURE_ROLE")
    or capture_config.role or "pilot"
assert(capture_role == "pilot" or capture_role == "reserve" or capture_role == "final",
    "Capture role must be pilot, reserve or final")
local dry_run = os.getenv("LEXIREAD_WSD_CAPTURE_DRY_RUN") == "1"
local configured_cap = tonumber(capture_config.cap or study_config.cap) or 12
assert(configured_cap >= 1, "Capture cap must be positive")

local page_filter
local filter_spec = os.getenv("LEXIREAD_WSD_CAPTURE_PAGES")
if filter_spec and filter_spec ~= "" then
    page_filter = {}
    for part in filter_spec:gmatch("([^,]+)") do
        local first, last = part:match("^(%d+)%s*%-%s*(%d+)$")
        if first then
            for page = tonumber(first), tonumber(last) do page_filter[page] = true end
        else
            local page = assert(tonumber(part), "Invalid page filter: " .. part)
            page_filter[page] = true
        end
    end
end

local function validTargetByte(context, surface, target_byte)
    if type(context) ~= "string" or context == "" then return false end
    if type(target_byte) ~= "number" or target_byte < 1 or target_byte > #context then return false end
    return context:sub(target_byte, target_byte + #surface - 1):lower() == surface:lower()
end

local report = {
    schema = "lexiread-wsd-capture-v2",
    status = "running",
    book = D.book,
    capture_mode = dry_run and "dry-run" or "capture",
    mode = mode_label,
    role = capture_role,
    phase = phase,
    cap = configured_cap,
    config_path = config_path,
    config_sha256 = os.getenv("LEXIREAD_WSD_STUDY_CONFIG_SHA256"),
    source_sha256 = os.getenv("LEXIREAD_WSD_SOURCE_SHA256"),
    page_filter = filter_spec,
    complete = page_filter == nil,
    pages = {},
    observations = {},
    painted_occurrence_ids = {},
    observed_occurrence_ids = {},
    lookup_counts_before = {},
    lookup_counts_after = {},
    lookup_count_checks = 0,
    context_missing = 0,
    target_byte_missing = 0,
}

local function countFor(key)
    local row = D.store:getWord(key)
    return row and row.lookup_count or 0
end

local function checkpoint()
    D.writeJson(D.output, report)
end

local function layoutRecord()
    local layout = D.currentLayout()
    local area = D.ui.view and D.ui.view.visible_area or {}
    local settings = D.plugin.autoHintSettings and D.plugin:autoHintSettings() or {}
    return {
        font_size = layout.font_size,
        line_spacing = layout.line_spacing,
        viewport = string.format("%sx%s", tostring(area.w), tostring(area.h)),
        hint_position = D.plugin:setting("hint_position"),
        min_band = settings.min_band or D.min_band,
        line_density = settings.line_density,
        include_specialist = settings.include_specialist,
        page_count = D.ui.document:getPageCount(true),
    }
end

local function layoutKey(layout)
    return string.format("%s/%s/%s/%s/%s/%s/%s",
        tostring(layout.font_size), tostring(layout.line_spacing), tostring(layout.viewport),
        tostring(layout.hint_position), tostring(layout.min_band),
        tostring(layout.line_density), tostring(layout.include_specialist))
end

local function paintedRows(page, layout)
    local rows = {}
    local ordinal = 0
    for _, item in ipairs(D.overlay.rendered or {}) do
        if item.auto and item.hint_box and type(item.hint_text) == "string" and item.hint_text ~= "" then
            ordinal = ordinal + 1
            local surface = item.word.key
            local lemma = item.canonical or surface
            local occurrence_id = string.format("%s:%d:%d:%s", D.book, page, ordinal, surface)
            rows[#rows + 1] = {
                occurrence_id = occurrence_id,
                candidate_id = occurrence_id,
                book = D.book,
                author = "",
                title = "",
                page = page,
                page_ordinal = ordinal,
                baseline_ordinal = ordinal,
                cap = configured_cap,
                locator = item.word.pos0,
                end_locator = item.word.pos1,
                surface = surface,
                display_surface = item.word.text,
                lookup_key = item.word.key,
                lemma = lemma,
                baseline_gloss = item.hint_text,
                painted = true,
                auto = true,
                layout = layout,
                layout_key = layoutKey(layout),
                mode = mode_label,
                phase = phase,
            }
            if type(capture_config.stratum) == "string" and capture_config.stratum ~= "" then
                rows[#rows].stratum = capture_config.stratum
            end
        end
    end
    return rows
end

local function observe(rows)
    local before = {}
    for _, row in ipairs(rows) do
        if before[row.surface] == nil then before[row.surface] = countFor(row.surface) end
    end
    local observed_ids = {}
    for _, row in ipairs(rows) do
        observed_ids[#observed_ids + 1] = row.occurrence_id
        local context
        local ok, result = pcall(Lookup.fromInline, D.ui, 0, {
            text = row.display_surface or row.surface,
            pos0 = row.locator, pos1 = row.end_locator,
        })
        if ok then context = result end
        if context and type(context.excerpt) == "string" and context.excerpt ~= "" then
            row.chapter = clean(context.chapter)
            row.title = clean(context.title)
            if not dry_run then
                row.context = context.excerpt
                row.target_byte = context.target_byte
            end
            row.context_status = "observed"
            local target_status = validTargetByte(context.excerpt,
                row.display_surface or row.surface, context.target_byte)
                and "valid" or (context.target_byte == nil and "missing" or "invalid")
            row.target_byte_status = target_status
            if target_status ~= "valid" then
                report.target_byte_missing = report.target_byte_missing + 1
            end
        else
            row.context_status = "missing_context"
            row.target_byte_status = "missing_context"
            report.context_missing = report.context_missing + 1
            if dry_run then row.context = nil end
        end
        row.lookup_count_before = before[row.surface]
    end
    for surface, count in pairs(before) do
        local after = countFor(surface)
        assert(after == count, "Automatic observation changed lookup count for " .. surface)
        for _, row in ipairs(rows) do
            if row.surface == surface then
                row.lookup_count_after = after
                row.lookup_count_unchanged = after
            end
        end
        report.lookup_counts_before[surface] = count
        report.lookup_counts_after[surface] = after
        report.lookup_count_checks = report.lookup_count_checks + 1
    end
    return observed_ids

local function paintedIds(rows)
    local ids = {}
    for _, row in ipairs(rows) do ids[#ids + 1] = row.occurrence_id end
    return ids
end

local function sameIds(left, right)
    if #left ~= #right then return false end
    local counts = {}
    for _, value in ipairs(left) do counts[value] = (counts[value] or 0) + 1 end
    for _, value in ipairs(right) do
        if not counts[value] then return false end
        counts[value] = counts[value] - 1
    end
    for _, count in pairs(counts) do
        if count ~= 0 then return false end
    end
    return true
end

local function capturePage(page)
    D.plugin:invalidatePage()
    local page_cache = D.waitFor("overlay page " .. page, 5, function()
        D.flush()
        local overlay = D.overlay
        local document = D.ui.document
        local live_page = document:getCurrentPage(true)
        local cache = overlay.page
        if live_page == page and cache and cache.number == page and cache.stats
            and cache.pos == document:getCurrentPos() and overlay.rendered and not overlay.failed then
            return cache
        end
        assert(not overlay.failed, "Word Wise paint failed on page " .. page)
    end)
    local layout = layoutRecord()
    local rows = paintedRows(page, layout)
    local before_ids = paintedIds(rows)
    local observed_ids = observe(rows)
    assert(sameIds(before_ids, observed_ids), "Observation changed painted IDs on page " .. page)
    local reread = paintedRows(page, layout)
    assert(sameIds(before_ids, paintedIds(reread)),
        "Painted occurrence IDs changed after observation on page " .. page)
    for _, row in ipairs(rows) do
        report.observations[#report.observations + 1] = row
        report.painted_occurrence_ids[#report.painted_occurrence_ids + 1] = row.occurrence_id
        report.observed_occurrence_ids[#report.observed_occurrence_ids + 1] = row.occurrence_id
    end
    report.pages[#report.pages + 1] = {
        page = page, painted = #rows, scanned = page_cache.stats.scanned,
        eligible = page_cache.stats.eligible, selected = page_cache.stats.selected,
        misses = #(page_cache.stats.misses or {}),
        layout = layout,
    }
    logger.info("LEXIREAD WSD CAPTURE V2 PAGE", D.book, page, #rows,
        "missing_context", report.context_missing)
end

D.run(function()
    D.open()
    Lookup = require("lexiread/lookup")
    local document = D.assertFullPagination()
    local total = document:getPageCount(true)
    assert(total > 0, "Book has no pages")
    local props = D.ui and D.ui.doc_props or {}
    local book_author = clean(props.authors)
    assert(book_author ~= "", "Book author metadata is required for split isolation")
    report.author = book_author
    report.title = clean(props.display_title or props.title)
    for _, row in ipairs(report.observations) do
        row.author = book_author
        row.title = report.title
    end
    report.book_path = D.ui.document.file
    report.runtime = {
        lua = _VERSION,
        luajit = jit and jit.version or nil,
        arch = jit and jit.arch or nil,
    }
    report.initial_layout = layoutRecord()
    report.page_count = total
    local covered, page_starts = {}, {}
    local visited, hidden, aliases, last_page = 0, 0, 0, 0
    local function liveDocument()
        return assert(D.ui and D.ui.document, "Reader document disappeared")
    end
    local function pageStart(page)
        local live = liveDocument()
        if live.hide_nonlinear_flows then
            return live._document:getPageXPointer(page, true)
        end
        return live:getPageXPointer(page)
    end
    local function hasVisibleWords(xpointer)
        local live = liveDocument()
        if not xpointer or xpointer == "" then return false end
        if not live:isXPointerInCurrentPage(xpointer) then return false end
        local start = live:getPrevVisibleWordStart(xpointer) or xpointer
        local finish = live:getNextVisibleWordEnd(start)
        if not finish then return false end
        local boxes = live:getScreenBoxesFromPositions(start, finish, true)
        return boxes and boxes[1] ~= nil
    end
    local function gotoPage(page)
        if D.ui.rolling and D.ui.document then
            D.ui.rolling:onGotoPage(page)
        else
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
            local native = liveDocument():getPageXPointer(page)
            assert(native and native ~= "", "No XPointer fallback for page " .. page)
            current = gotoXPointer(native)
            if current ~= page then current = gotoPage(page) end
        end
        local visible_alias = current ~= page and hasVisibleWords(first)
        if visible_alias then
            aliases = aliases + 1
            report.page_aliases = report.page_aliases or {}
            report.page_aliases[page] = current
            last_page = page
        elseif current ~= page then
            local live = liveDocument()
            local is_hidden = live:hasHiddenFlows() and live:getPageFlow(page) > 0
            report.non_rendered_pages = report.non_rendered_pages or {}
            report.non_rendered_pages[#report.non_rendered_pages + 1] = {
                page = page, visible_page = current, xpointer = first,
                reason = is_hidden and "nonlinear flow hidden by reader" or "page not reached",
            }
            assert(is_hidden, "Could not reach visible page " .. page)
            hidden = hidden + 1
            last_page = page
        else
            assert(D.ui.view.view_mode == "page", "Page mode changed during capture")
            assert(D.ui.document:getVisiblePageCount() == 1, "Spread mode appeared during capture")
            assert(UIManager:getTopmostVisibleWidget() == D.ui, "A dialog blocked page " .. page)
            if not page_filter or page_filter[page] then
                capturePage(page)
                visited = visited + 1
                covered[page] = true
            end
            last_page = page
        end
        if page == total then
            local live = liveDocument()
            local count = live:getPageCount(true)
            if count > total then
                for walked = 1, total do
                    assert(pageStart(walked) == page_starts[walked],
                        "Page start moved during capture at page " .. walked)
                end
                total = count
                report.page_count = total
                report.page_growth = (report.page_growth or 0) + 1
                logger.info("LEXIREAD WSD CAPTURE V2 GROWTH", D.book, total)
            else
                assert(count == total, "Page count shrank during capture")
                if live:hasHiddenFlows() then
                    assert(current == live:getLastLinearPage(),
                        "Did not reach the last visible page")
                end
            end
        end
        if page % 25 == 0 then
            checkpoint()
            coroutine.yield(0)
        end
        page = page + 1
    end
    report.current_page = nil
    for alias, visible_page in pairs(report.page_aliases or {}) do
        assert(covered[visible_page], "Alias " .. alias .. " points to an unchecked page " .. visible_page)
    end
    if page_filter then
        report.coverage = "filtered"
        report.complete = false
    else
        assert(visited + hidden + aliases == total, "Did not account for every page")
        assert(last_page == total, "Did not reach the final page")
        report.coverage = "complete"
        report.complete = true
    end
    report.visited = visited
    report.hidden = hidden
    report.aliases = aliases
    report.last_page = last_page
    report.final_page_count = D.assertFullPagination():getPageCount(true)
    assert(report.final_page_count == total, "Page count changed after capture")
    report.final_layout = layoutRecord()
    report.painted_occurrences = #report.observations
    local census_pages = {}
    for _, page in ipairs(report.pages) do
        census_pages[tostring(page.page)] = page.painted
    end
    report.census = {
        complete = report.complete,
        page_count = report.final_page_count,
        painted_total = #report.observations,
        pages = census_pages,
    }
    report.status = "pass"
    checkpoint()
    D.finish("LEXIREAD WSD CAPTURE V2 PASS", D.book, report.capture_mode,
        "painted", report.painted_occurrences, "pages", visited,
        "missing_context", report.context_missing)
end, function(err)
    if report.status == "running" then report.status = "fail" end
    report.failure = tostring(err)
    checkpoint()
end)