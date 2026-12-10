-- Find a real page rich in eligible polysemous words for performance stress only.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "lesk-stress" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local logger = require("logger")

local function readJson(path)
    local file = assert(io.open(path, "rb"))
    local value = require("json").decode(assert(file:read("*a")))
    file:close()
    return value
end

D.run(function()
    D.open()
    local Data = require("lexiread/lesk_data")
    local inventory = readJson(assert(os.getenv("LEXIREAD_LESK_MANIFEST"), "Stress needs inventory.json"))
    local pages = {}
    for _, row in ipairs(inventory.lemmas or {}) do
        if row.book == D.book and Data.entries[row.canonical] then
            for ordinal, found in ipairs(D.findTargets(row.surface)) do
                local hint = D.plugin:autoHintFor(row.surface)
                if hint then
                    local page = found.page
                    pages[page] = pages[page] or {}
                    pages[page][#pages[page] + 1] = {
                        candidate_id = string.format("stress:%s:%s:%d", row.book, row.surface, ordinal),
                        book = row.book, lemma = row.canonical, surface = row.surface, occurrence = ordinal,
                        split = "benchmark",
                        native = {
                            page = page, locator = found.hit.start, end_locator = found.hit["end"],
                            rendered = true, baseline_gloss = hint, lookup_count_unchanged = 0,
                            baseline_for_performance_only = true,
                        },
                    }
                end
            end
        end
    end
    local ranked = {}
    for page, rows in pairs(pages) do ranked[#ranked + 1] = { page = page, rows = rows } end
    table.sort(ranked, function(a, b)
        if #a.rows ~= #b.rows then return #a.rows > #b.rows end
        return a.page < b.page
    end)
    local chosen = assert(ranked[1], "No real dense Lesk page found")
    local document = D.ui.document
    table.sort(chosen.rows, function(a, b)
        return document:compareXPointers(a.native.locator, b.native.locator) == -1
    end)
    local before_cap = #chosen.rows
    local cases = {}
    for index = 1, math.min(12, before_cap) do cases[index] = chosen.rows[index] end
    local report = {
        schema = "lexiread-lesk-stress-manifest-v1", status = "pass",
        config = {
            stress_only = true, no_gold_or_quality_use = true,
            selected_page = chosen.page, eligible_before_cap = before_cap,
            scoring_cap = 12, capped_at_start = before_cap > 12,
        },
        cases = cases,
    }
    D.writeJson(D.output, report)
    logger.info("LEXIREAD LESK STRESS PAGE", chosen.page, "eligible", before_cap, "selected", #cases)
    D.finish("LEXIREAD LESK STRESS PASS", D.book, "page", chosen.page, "candidates", #cases)
end, true)
