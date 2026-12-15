-- Capture intact book sentences and native word positions for hint selection.
--
-- Runs as a KOReader user patch through tests/real_book_driver.lua in an
-- isolated profile. Only the capture JSON is written, below the local
-- .lexiread-local/word-hint/ tree. The reader's history, known/hidden words,
-- schedules and dictionary data are never read as labels.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "capture" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")
local Overlay, Words

local function quitNow(code)
    pcall(function() UIManager:quit(code) end)
    io.stdout:flush()
    io.stderr:flush()
    os.exit(code, true)
end

D.finish = function(marker, ...)
    logger.info(marker, ...)
    quitNow(0)
end

D.fail = function(err)
    logger.err("LEXIREAD HINT CAPTURE FAIL", D.book, debug.traceback(tostring(err)))
    quitNow(1)
end

local INLINE_TAGS = {
    span = true, i = true, em = true, b = true, strong = true, a = true,
    small = true, sup = true, sub = true, font = true, u = true, cite = true,
    q = true, abbr = true, code = true, kbd = true, s = true, strike = true,
    wbr = true, var = true, mark = true, del = true, ins = true, big = true,
}

local function blockPath(path)
    local current = path or ""
    current = current:gsub("/text%(%)[^/]*$", "")
    current = current:gsub("/text%(%d+%)%[^/]*$", "")
    for _ = 1, 12 do
        local prefix, tag, index = current:match("^(.*)/([%a]+)(%[?%d*%]?)$")
        if not prefix or not INLINE_TAGS[tag] then break end
        current = prefix
        if current == "" then break end
    end
    return current
end

local function tagOf(path)
    return (path or ""):match("/([%a]+)%[?%d*%]?$") or ""
end

local function pageStart(document, page)
    if document.hide_nonlinear_flows then
        return document._document:getPageXPointer(page, true)
    end
    return document:getPageXPointer(page)
end

local function waitFor(description, seconds, check)
    for _ = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    error("Timed out waiting for " .. description)
end

local function gotoPage(page, total)
    for _ = 1, 6 do
        D.waitReader(15)
        local document = D.ui.document
        if document then
            local ok = pcall(function()
                if D.ui.rolling and D.ui.rolling.onGotoPage then
                    D.ui.rolling:onGotoPage(page)
                else
                    document:gotoPage(page)
                end
            end)
            if not ok then
                D.waitReader(15)
                document = D.ui.document
            end
            if document then
                D.flush()
                D.refreshReader()
                local current = D.ui and D.ui.document and D.ui.document:getCurrentPage(true)
                if current == page then return page, document end
                local native = page <= total and D.ui.document:getPageXPointer(page)
                if native then
                    pcall(function() D.ui.rolling:onGotoXPointer(native) end)
                    D.flush()
                    D.refreshReader()
                    current = D.ui and D.ui.document and D.ui.document:getCurrentPage(true)
                    if current == page then return page, D.ui.document end
                end
            end
        end
        coroutine.yield(0.1)
    end
    error("Could not reach page " .. tostring(page))
end

local function scannerOverlay(document)
    local overlay = Overlay.new(document, 0, 1, function(err)
        logger.warn("Lexiread hint capture scanner:", err)
    end)
    local probe = {
        lookup = function(key, text)
            if type(key) ~= "string" or key == "" then return nil end
            return { key = key, canonical = key, band = 5, specialist = 0 }
        end,
        disabled = {},
        hint = function() return "probe" end,
        line_density = 2,
    }
    overlay:configure(true, nil, {}, "above", probe, 1, {}, {})
    return overlay
end

local function encodeBoxes(boxes)
    local out = {}
    for _, box in ipairs(boxes or {}) do
        out[#out + 1] = {
            x = box.x, y = box.y, w = box.w, h = box.h,
        }
    end
    return out
end

D.run(function()
    local output_dir = assert(D.output, "Set LEXIREAD_REAL_BOOK_OUTPUT")
    D.open()
    local document = D.assertFullPagination()
    Overlay = assert(package.loaded["lexiread/overlay"] or require("lexiread/overlay"),
        "LexiRead overlay module did not load")
    Words = assert(package.loaded["lexiread/words"] or require("lexiread/words"),
        "LexiRead words module did not load")
    local epub_sha = os.getenv("LEXIREAD_HINT_CAPTURE_SHA256")
    if not epub_sha or epub_sha == "" then
        local sha2_ok, sha2 = pcall(require, "ffi/sha2")
        if sha2_ok and sha2 and sha2.sha256 then
            local file = assert(io.open(document.file, "rb"))
            local data = file:read("*a")
            file:close()
            epub_sha = sha2.sha256(data)
        end
    end
    assert(epub_sha and epub_sha:match("^[0-9a-fA-F]+$") and #epub_sha == 64,
        "Set LEXIREAD_HINT_CAPTURE_SHA256 to the EPUB SHA-256")
    local page_count = document:getPageCount(true)
    local layout = D.currentLayout()
    local area = D.ui.view.visible_area

    -- Keep the normal automatic policy on so rendered hints can be compared
    -- with scanner candidates, but never write labels or lookup history.
    D.plugin:changeSetting("overlay_enabled", 1)
    D.plugin:changeSetting("overlay_hints", 1)
    D.plugin:changeSetting("overlay_underline", 1)
    D.plugin:changeSetting("hint_position", 1)
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("auto_hint_min_band", 5)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:changeSetting("auto_line_density", 2)
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    D.plugin:refreshOverlay(true)
    D.flush()

    local blocks, block_by_path, block_order = {}, {}, {}
    local pages = {}
    local token_seen = {}
    local coverage = {
        pages_visited = 0,
        pages_unreachable = 0,
        raw_tokens = 0,
        scanner_candidates = 0,
        scanner_unmatched_raw = 0,
        raw_unmatched_scanner = 0,
        blocks = 0,
        blocks_without_text = 0,
    }
    local unmatched_raw_records = {}
    local unmatched_scanner_records = {}
    local scanner = scannerOverlay(document)
    local hidden_pages = {}

    for page = 1, page_count do
        local current, live_document = gotoPage(page, page_count)
        if current ~= page then
            hidden_pages[#hidden_pages + 1] = page
            coverage.pages_unreachable = coverage.pages_unreachable + 1
        else
            document = live_document or D.ui.document
            local first = pageStart(document, page)
            local last
            if page < page_count then
                last = pageStart(document, page + 1)
            end
            local page_record = {
                page = page,
                first = first,
                last = last,
                scanner = {},
                rendered = {},
                rendered_stats = nil,
                visible = true,
            }
            local words = {}
            local function scanRange()
                local _, automatic, stats = scanner:scan(first, last, area.w, area.h)
                return automatic or {}, stats
            end
            local automatic, stats = scanRange()
            coverage.scanner_candidates = coverage.scanner_candidates + #automatic
            local scanner_by_span = {}
            for index, item in ipairs(automatic) do
                local span_key = tostring(item.pos0) .. "|" .. tostring(item.pos1)
                scanner_by_span[span_key] = item
                local boxes = {}
                pcall(function()
                    boxes = document:getScreenBoxesFromPositions(item.pos0, item.pos1, true) or {}
                end)
                page_record.scanner[#page_record.scanner + 1] = {
                    key = item.key, text = item.text, pos0 = item.pos0, pos1 = item.pos1,
                    order = item.order, boxes = encodeBoxes(boxes),
                }
            end

            -- Native raw tokens before any difficulty or label filter.
            local start = document:getPrevVisibleWordStart(first) or first
            local order = 0
            local nodes, blocks_on_page = {}, {}
            while start and order < 5000 do
                local finish = document:getNextVisibleWordEnd(start)
                if not finish or document:compareXPointers(start, finish) ~= 1 then break end
                if last and document:compareXPointers(start, last) ~= 1 then break end
                if document:compareXPointers(first, finish) == 1 then
                    order = order + 1
                    local span_key = tostring(start) .. "|" .. tostring(finish)
                    if not token_seen[span_key] then
                        token_seen[span_key] = true
                        local raw
                        pcall(function() raw = document:getTextFromXPointers(start, finish, false) end)
                        if type(raw) ~= "string" then raw = "" end
                        local node_path = start:match("^(.*)%.%d+$") or start
                        local node_text = nodes[node_path]
                        if node_text == nil then
                            local ok, value = pcall(document.getTextFromXPointer, document, start)
                            node_text = ok and type(value) == "string" and value or ""
                            nodes[node_path] = node_text
                        end
                        local bpath = blockPath(node_path)
                        local block = block_by_path[bpath]
                        if not block then
                            local block_text = ""
                            if bpath ~= "" then
                                local ok, value = pcall(document.getTextFromXPointer, document, bpath .. ".0")
                                if ok and type(value) == "string" then block_text = value end
                            end
                            if block_text == "" then
                                coverage.blocks_without_text = coverage.blocks_without_text + 1
                            end
                            block = {
                                path = bpath,
                                tag = tagOf(bpath),
                                text = block_text,
                                page_first = page,
                                page_last = page,
                                words = {},
                                native_raw = 0,
                                scanner_matched = 0,
                                scanner_unmatched = 0,
                            }
                            block_by_path[bpath] = block
                            block_order[#block_order + 1] = block
                            coverage.blocks = coverage.blocks + 1
                        end
                        if block.page_last < page then block.page_last = page end
                        if not blocks_on_page[bpath] then blocks_on_page[bpath] = true end
                        local matched = scanner_by_span[span_key]
                        local token = {
                            text = raw,
                            key = Words.key(raw),
                            pos0 = start,
                            pos1 = finish,
                            page = page,
                            order = order,
                            scanner_match = matched ~= nil and matched.key == Words.key(raw) or false,
                        }
                        block.words[#block.words + 1] = token
                        block.native_raw = block.native_raw + 1
                        if token.scanner_match then block.scanner_matched = block.scanner_matched + 1 end
                        coverage.raw_tokens = coverage.raw_tokens + 1
                        words[#words + 1] = {
                            key = Words.key(raw), pos0 = start, pos1 = finish,
                            order = order, block = bpath, scanner_match = token.scanner_match,
                        }
                    end
                end
                local next_start = document:getNextVisibleWordStart(start)
                if not next_start or document:compareXPointers(start, next_start) ~= 1 then break end
                start = next_start
            end

            -- Compare raw spans against scanner spans, including contractions
            -- that the scanner merges from multiple native fragments.
            for _, item in ipairs(page_record.scanner) do
                local exact = false
                for _, raw_item in ipairs(words) do
                    if raw_item.pos0 == item.pos0 and raw_item.pos1 == item.pos1 then
                        exact = true
                        break
                    end
                end
                if not exact then
                    coverage.scanner_unmatched_raw = coverage.scanner_unmatched_raw + 1
                    unmatched_scanner_records[#unmatched_scanner_records + 1] = {
                        page = page, key = item.key, text = item.text,
                        pos0 = item.pos0, pos1 = item.pos1,
                    }
                end
            end
            for _, raw_item in ipairs(words) do
                if not raw_item.scanner_match then
                    local overlaps = false
                    for _, item in ipairs(page_record.scanner) do
                        if document:compareXPointers(item.pos0, raw_item.pos1) == 1
                            and document:compareXPointers(raw_item.pos0, item.pos1) == 1 then
                            overlaps = true
                            break
                        end
                    end
                    raw_item.scanner_overlap = overlaps
                    if not overlaps then
                        coverage.raw_unmatched_scanner = coverage.raw_unmatched_scanner + 1
                        unmatched_raw_records[#unmatched_raw_records + 1] = {
                            page = page, key = raw_item.key, text = raw_item.text,
                            pos0 = raw_item.pos0, pos1 = raw_item.pos1,
                        }
                    end
                end
            end
            page_record.scan_stats = stats and { scanned = stats.scanned } or nil

            -- Let the real overlay paint to compare actual rendered positions.
            local function let_overlay()
                D.plugin:refreshOverlay(true)
                D.flush()
                local painted = false
                pcall(function()
                    waitFor("overlay paint page " .. page, 2, function()
                        if D.overlay and D.overlay.page and D.overlay.page.number == page
                            and D.overlay.rendered ~= nil and not D.overlay.failed then
                            painted = true
                            return true
                        end
                        D.flush()
                    end)
                end)
                if painted and D.overlay and D.overlay.rendered then
                    for _, item in ipairs(D.overlay.rendered) do
                        local word = item.word or {}
                        page_record.rendered[#page_record.rendered + 1] = {
                            key = word.key, text = word.text, pos0 = word.pos0, pos1 = word.pos1,
                            auto = item.auto and true or false, hint = item.hint_text,
                            painted = item.hint_box ~= nil,
                        }
                    end
                    local pstats = D.overlay.page and D.overlay.page.stats
                    if pstats then
                        page_record.rendered_stats = {
                            scanned = pstats.scanned, eligible = pstats.eligible,
                            selected = pstats.selected, misses = #(pstats.misses or {}),
                        }
                    end
                end
            end
            let_overlay()
            pages[#pages + 1] = page_record
            coverage.pages_visited = coverage.pages_visited + 1
            logger.info("LEXIREAD HINT CAPTURE PAGE", D.book, page, page_count,
                "raw", #words, "scanner", #page_record.scanner,
                "rendered", #page_record.rendered)
        end
        if page % 25 == 0 then coroutine.yield(0) end
    end

    -- Preserve blocks with words only, in first-appearance order.
    for _, block in ipairs(block_order) do
        if #block.words > 0 then
            blocks[#blocks + 1] = block
        end
    end
    coverage.blocks = #blocks

    local report = {
        schema = 1,
        kind = "hint_selection_capture",
        book = D.book,
        epub_sha256 = epub_sha:lower(),
        page_count = page_count,
        layout = {
            visible_width = area.w,
            visible_height = area.h,
            font_size = layout.font_size,
            line_spacing = layout.line_spacing,
        },
        settings = {
            auto_hints = 1,
            auto_hint_min_band = 5,
            auto_hint_include_specialist = 1,
            auto_line_density = 2,
            hint_dictionary = "lexiread-hints",
            hint_position = 1,
        },
        pages = pages,
        blocks = blocks,
        hidden_pages = hidden_pages,
        coverage = coverage,
    }
    D.writeJson(output_dir .. "/capture-" .. D.book .. ".json", report)

    -- Separate unmatched records are reported explicitly, never silently
    -- dropped from coverage.
    local unmatched_path = output_dir .. "/capture-" .. D.book .. "-unmatched.json"
    local unmatched = {
        schema = 1,
        book = D.book,
        epub_sha256 = epub_sha:lower(),
        raw_unmatched_scanner = unmatched_raw_records,
        scanner_unmatched_raw = unmatched_scanner_records,
    }
    D.writeJson(unmatched_path, unmatched)

    logger.info("LEXIREAD HINT CAPTURE PASS", D.book, "pages", coverage.pages_visited,
        "blocks", #blocks, "raw", coverage.raw_tokens,
        "scanner", coverage.scanner_candidates,
        "unmatched_scanner", coverage.raw_unmatched_scanner)
    D.finish("LEXIREAD HINT CAPTURE PASS", D.book, coverage.pages_visited,
        #blocks, coverage.raw_tokens)
end)
