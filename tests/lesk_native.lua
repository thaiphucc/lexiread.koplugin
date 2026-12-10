-- Native observation-only Lesk probe. Never replaces a painted baseline hint.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "lesk-observe"
    and os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "lesk-benchmark" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local Socket = require("socket")
local logger = require("logger")
local Observer, Lookup

local function now()
    return Socket.gettime() * 1000
end

local function readJson(path)
    local file = assert(io.open(path, "rb"))
    local content = assert(file:read("*a"))
    file:close()
    return require("json").decode(content)
end

local function countFor(key)
    local row = D.store:getWord(key)
    return row and row.lookup_count or 0
end

local function groupsFor(manifest)
    local split = os.getenv("LEXIREAD_LESK_SPLIT") or "all"
    local only_case = os.getenv("LEXIREAD_LESK_CASE")
    if only_case == "" then only_case = nil end
    local groups, order = {}, {}
    for _, row in ipairs(manifest.cases or {}) do
        if row.book == D.book and (split == "all" or row.split == split)
            and (not only_case or row.candidate_id == only_case) then
            local page = row.native.page
            local key = tostring(page)
            if not groups[key] then
                groups[key] = { page = page, rows = {} }
                order[#order + 1] = groups[key]
            end
            local occurrences = groups[key].rows
            occurrences[#occurrences + 1] = row
        end
    end
    table.sort(order, function(a, b) return a.page < b.page end)
    assert(#order > 0, "No locked Lesk cases for " .. D.book .. "/" .. split)
    return order
end

local function extract(rows)
    local started = now()
    for _, row in ipairs(rows) do
        local context = Lookup.fromInline(D.ui, 0, {
            text = row.surface, pos0 = row.native.locator, pos1 = row.native.end_locator,
        })
        row.sentence = context and context.excerpt or ""
        row.target_byte = context and context.target_byte or nil
    end
    return now() - started
end

local function prediction(result, split)
    return {
        candidate_id = result.candidate_id, split = split, status = result.status,
        fallback_reason = result.fallback_reason, sense_id = result.sense_id, gloss = result.gloss,
        scores = result.scores, context_tokens = result.context_tokens,
        window_bytes = result.window_bytes, cached = result.cached,
    }
end

D.run(function()
    local opened = now()
    D.open()
    local open_ms = now() - opened

    collectgarbage("collect")
    local before_modules = collectgarbage("count")
    local required = now()
    Observer = require("lexiread/lesk_observer")
    Lookup = require("lexiread/lookup")
    local method = os.getenv("LEXIREAD_WSD_METHOD")
    local score_function
    if method and method ~= "" then
        local adapter = dofile(assert(os.getenv("LEXIREAD_WSD_ADAPTER"), "Set LEXIREAD_WSD_ADAPTER"))
        local thresholds = {
            min_score = assert(tonumber(os.getenv("LEXIREAD_WSD_MIN_SCORE")), "Set WSD minimum score"),
            min_margin = assert(tonumber(os.getenv("LEXIREAD_WSD_MIN_MARGIN")), "Set WSD minimum margin"),
        }
        score_function = adapter.create(method, thresholds)
    end
    local module_load_ms = now() - required
    collectgarbage("collect")
    local after_modules = collectgarbage("count")

    local manifest = readJson(assert(os.getenv("LEXIREAD_LESK_MANIFEST"),
        "Set LEXIREAD_LESK_MANIFEST to the locked corpus"))
    local groups = groupsFor(manifest)
    local report = {
        schema = "lexiread-lesk-native-observation-v1", status = "running", book = D.book,
        split = os.getenv("LEXIREAD_LESK_SPLIT") or "all",
        config = {
            host = "stock KOReader desktop WSL", viewport = { 430, 620 }, color = false,
            font_size = 28, line_spacing = 175, max_scores_per_page = 12,
            page_trials = tonumber(os.getenv("LEXIREAD_LESK_PAGE_TRIALS")) or 8,
            scorer_warm = tonumber(os.getenv("LEXIREAD_LESK_SCORER_WARM")) or 250,
            result_cache = false, min_overlap = 2, min_margin = 1,
            wsd_method = method, wsd_min_score = tonumber(os.getenv("LEXIREAD_WSD_MIN_SCORE")),
            wsd_min_margin = tonumber(os.getenv("LEXIREAD_WSD_MIN_MARGIN")),
        },
        resources = {
            open_ms = open_ms, lesk_module_load_ms = module_load_ms,
            lesk_heap_before_gc_kib = before_modules,
            lesk_heap_after_gc_kib = after_modules,
            lesk_heap_added_kib = after_modules - before_modules,
        },
        pages = {}, results = {},
    }
    local layout = D.currentLayout()
    local page_trials = report.config.page_trials
    local scorer_warm = report.config.scorer_warm
    assert(page_trials >= 2, "At least two page trials are needed for warm timing")
    assert(scorer_warm >= 200, "Scorer benchmark requires at least 200 warm rounds")

    for _, group in ipairs(groups) do
        local first = group.rows[1]
        D.gotoTarget({ start = first.native.locator, ["end"] = first.native.end_locator })
        assert(D.ui.document:getCurrentPage(true) == group.page,
            "Native page changed after navigating locked occurrence")
        local observer = Observer.new({ cache_results = false, score_function = score_function })
        local scope = {
            document = D.book, page = group.page,
            layout = string.format("28/175/430x620/%s/%s", layout.font_size, layout.line_spacing),
        }
        local page = {
            page = group.page, candidates = #group.rows, trials = {}, scorer_ms = {},
        }
        local context_cold = extract(group.rows)
        local scoring_started = now()
        local results, summary = observer:score_page(group.rows, scope)
        page.overflow = summary.overflow
        page.context_cold_ms = context_cold
        page.scoring_cold_ms = now() - scoring_started
        for index, result in ipairs(results) do
            local split = group.rows[index].split
            local output = prediction(result, split)
            output.book = D.book
            output.page = group.page
            report.results[#report.results + 1] = output
        end
        for index, row in ipairs(group.rows) do
            assert(countFor(row.surface) == (row.native.lookup_count_unchanged or 0),
                "Observation changed lookup count for " .. row.candidate_id)
        end

        -- At least 250 additional warm scorer rounds on prepared contexts.
        for _ = 1, scorer_warm do
            local started = now()
            observer:score_page(group.rows, scope)
            page.scorer_ms[#page.scorer_ms + 1] = now() - started
        end

        for trial = 1, page_trials do
            local with_lesk_first = trial % 2 == 0
            local record = { trial = trial, order = with_lesk_first and "AB" or "BA" }
            local function variant(with_lesk)
                local started = now()
                D.overlay:resetLayout()
                D.flush()
                local paint_ms = now() - started
                local added = 0
                if with_lesk then
                    local context_ms = extract(group.rows)
                    local scoring_started = now()
                    observer:score_page(group.rows, scope)
                    local scoring_ms = now() - scoring_started
                    record.context_ms = context_ms
                    record.scoring_ms = scoring_ms
                    added = context_ms + scoring_ms
                    record.total_added_ms = added
                end
                return paint_ms, added
            end
            if with_lesk_first then
                record.baseline_paint_ms = select(1, variant(false))
                record.lesk_paint_ms = select(1, variant(true))
            else
                record.lesk_paint_ms = select(1, variant(true))
                record.baseline_paint_ms = select(1, variant(false))
            end
            record.pair_paint_delta_ms = record.lesk_paint_ms - record.baseline_paint_ms
            page.trials[#page.trials + 1] = record
        end
        page.observer_stats = observer.stats
        collectgarbage("collect")
        local after_gc = collectgarbage("count")
        report.resources.experiment_heap_added_kib = after_gc - after_modules
        report.resources.experiment_heap_after_last_page_gc_kib = after_gc
        report.pages[#report.pages + 1] = page
        D.writeJson(D.output, report)
        logger.info("LEXIREAD LESK OBSERVED PAGE", D.book, group.page, #group.rows,
            "pages", #report.pages, #groups)
    end
    report.status = "pass"
    D.writeJson(D.output, report)
    D.finish("LEXIREAD LESK OBSERVE PASS", D.book, report.split,
        "pages", #report.pages, "predictions", #report.results)
end, true)
