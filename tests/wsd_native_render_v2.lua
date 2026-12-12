-- Test-only native probe: real KOReader placement/paint parity for WSD v2.
--
-- This file is an entry patch, not a production change. It observes the
-- actual overlay render path, then injects one candidate gloss at a time via
-- a temporary wrapper around the production auto-hint builder. The observed
-- painted occurrence IDs come from D.overlay.rendered after real placement,
-- never from a synthetic row flag.
--
-- Required environment:
--   LEXIREAD_REAL_BOOK_MODE=wsd-native-render-v2
--   LEXIREAD_REAL_BOOK_NAME, LEXIREAD_REAL_BOOK_OUTPUT
--   LEXIREAD_WSD_RENDER_TARGET (surface/word to replace; must be unique on
--     the painted page so the injected key identifies exactly one occurrence)
-- Optional:
--   LEXIREAD_WSD_RENDER_PAGE (default: page containing the target)
--   LEXIREAD_WSD_RENDER_CANDIDATE (long candidate; default: long filler)
--   LEXIREAD_WSD_RENDER_NEIGHBOR (surface of a same-line neighbor to protect)
--
-- The probe never edits plugin files, word selection, lookup counts, or stable
-- settings. It fails when no real painted baseline / neighbor is available or
-- when the page has fewer than 13 real baseline hints (the overflow boundary
-- this task must exercise).
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "wsd-native-render-v2" then return end

local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))

local target = assert(os.getenv("LEXIREAD_WSD_RENDER_TARGET"),
    "Set LEXIREAD_WSD_RENDER_TARGET")
local neighbor_surface = os.getenv("LEXIREAD_WSD_RENDER_NEIGHBOR")
local requested_page = tonumber(os.getenv("LEXIREAD_WSD_RENDER_PAGE"))
local candidate = os.getenv("LEXIREAD_WSD_RENDER_CANDIDATE")
if not candidate or candidate == "" then
    candidate = string.rep("an overlong replacement gloss that cannot be placed ", 3)
end
local CAP = 12
local MIN_BASELINE = 13
local MAX_HINT_BYTES = 160

local function renderedItems()
    local items = {}
    for _, item in ipairs(D.overlay.rendered or {}) do
        if item.hint_box and item.hint_text and item.word then
            items[#items + 1] = item
        end
    end
    return items
end

-- Snapshot the real post-paint frame in paint order. Ordinals can shift when
-- a hint disappears, so identity uses the book, page and source positions.
local function snapshot()
    local result = {}
    for index, item in ipairs(renderedItems()) do
        local copy = {
            index = index,
            ordinal = index,
            key = item.word.key,
            text = item.word.text,
            pos0 = item.word.pos0,
            pos1 = item.word.pos1,
            boxes = item.word.boxes,
            hint_text = item.hint_text,
            auto = item.auto,
            page = D.ui.document:getCurrentPage(true),
        }
        copy.occurrence_id = table.concat({
            D.book, tostring(copy.page), tostring(copy.key),
            tostring(copy.pos0), tostring(copy.pos1),
        }, ":")
        result[#result + 1] = copy
    end
    return result
end

local function ids(items)
    local result = {}
    for index, item in ipairs(items) do result[index] = item.occurrence_id end
    return result
end

local function sameIds(left, right)
    if #left ~= #right then return false end
    for index = 1, #left do
        if left[index] ~= right[index] then return false end
    end
    return true
end

local function findPage()
    if requested_page then
        D.ui.rolling:onGotoPage(requested_page)
        D.flush()
        D.waitReader(10)
        return requested_page
    end
    local hit = assert(D.findTarget(target), "real target not found: " .. target)
    D.gotoTarget(hit)
    return D.ui.document:getCurrentPage(true)
end

local function paintBaseline()
    D.plugin:refreshOverlay(true)
    D.flush()
    return snapshot()
end

local function occurrences_on_page(word)
    local page = D.ui.document:getCurrentPage(true)
    return #D.findTargets(word, page, page)
end

local function verifyBaseline()
    local items = paintBaseline()
    local stats = D.overlay.page and D.overlay.page.stats or {}
    local reasons = {}
    for _, miss in ipairs(stats.misses or {}) do
        reasons[miss.reason] = (reasons[miss.reason] or 0) + 1
    end
    assert(#items >= MIN_BASELINE,
        string.format("real page has %d baseline hints; need at least %d (scanned=%s eligible=%s selected=%s fit=%d spacing=%d no_gloss=%d geometry=%d)",
            #items, MIN_BASELINE, tostring(stats.scanned), tostring(stats.eligible),
            tostring(stats.selected), reasons.fit or 0, reasons.spacing or 0,
            reasons.no_gloss or 0, reasons.geometry_budget or 0))
    local found_target, found_neighbor = 0, 0
    for _, item in ipairs(items) do
        if item.key == target then found_target = found_target + 1 end
        if neighbor_surface and item.key == neighbor_surface then
            found_neighbor = found_neighbor + 1
        end
    end
    assert(found_target == 1,
        "target must occur exactly once on the painted page: " .. target)
    assert(occurrences_on_page(target) == 1,
        "target must occur exactly once on the real page so key injection is singular")
    if neighbor_surface then
        assert(found_neighbor == 1,
            "neighbor must occur exactly once on the painted page: " .. neighbor_surface)
        assert(occurrences_on_page(neighbor_surface:lower()) == 1,
            "neighbor must occur exactly once on the real page")
    end
    return items
end

-- Cap before any context extraction or scoring, using the full-page ordinal
-- of actual painted hints.
local function admitted(items)
    local rows = {}
    for index, item in ipairs(items) do
        if index > CAP then break end
        local row = D.store:getWord(item.key)
        rows[#rows + 1] = {
            candidate_id = item.occurrence_id,
            page = item.page,
            page_ordinal = index,
            baseline_ordinal = index,
            cap_eligible = true,
            locator = item.pos0,
            end_locator = item.pos1,
            surface = item.key,
            lemma = item.key,
            baseline_gloss = item.hint_text,
            lookup_count_before = row and row.lookup_count or 0,
        }
    end
    return rows
end

local function extract_only_admitted(rows)
    local Lookup = require("lexiread/lookup")
    local count = 0
    for _, row in ipairs(rows) do
        local context = Lookup.fromInline(D.ui, 0, {
            text = row.surface, pos0 = row.locator, pos1 = row.end_locator,
        })
        assert(context and type(context.excerpt) == "string" and context.excerpt ~= "",
            "admitted real occurrence has no context: " .. row.candidate_id)
        assert(type(context.target_byte) == "number"
            and context.target_byte >= 1 and context.target_byte <= #context.excerpt,
            "admitted real occurrence has an invalid target byte: " .. row.candidate_id)
        local surface = row.surface
        assert(context.excerpt:sub(context.target_byte,
            context.target_byte + #surface - 1):lower() == surface:lower(),
            "target byte does not address the admitted surface: " .. row.candidate_id)
        count = count + 1
    end
    return count
end

-- Run the production paint path with a temporary replacement for the one
-- occurrence whose key is unique on this page. refreshOverlay() rebuilds
-- auto_hints through buildAutoHints(), so patching the old table would be
-- lost; wrap the builder and patch the freshly returned table instead.
local function paint_candidate(chosen)
    local original_build = D.plugin.buildAutoHints
    D.plugin.buildAutoHints = function(self, ...)
        local auto = original_build(self, ...)
        if auto then
            local original_hint = auto.hint
            auto.hint = function(key, canonical, surface)
                if key == chosen.key then return candidate end
                return original_hint(key, canonical, surface)
            end
        end
        return auto
    end
    local ok, items = pcall(function()
        D.plugin:refreshOverlay(true)
        D.flush()
        D.screenshot("02-variant")
        return snapshot()
    end)
    D.plugin.buildAutoHints = original_build
    D.plugin:refreshOverlay(true)
    D.flush()
    if not ok then error(items) end
    return items
end

local function restore_baseline()
    D.plugin:refreshOverlay(true)
    D.flush()
    return snapshot()
end

D.run(function()
    D.open()
    local page = findPage()
    local baseline = verifyBaseline()
    D.screenshot("01-baseline")
    local baseline_ids = ids(baseline)
    local baseline_counts = {}
    for _, item in ipairs(baseline) do
        local row = D.store:getWord(item.key)
        baseline_counts[item.key] = row and row.lookup_count or 0
    end
    local admitted_rows = admitted(baseline)
    local context_count = extract_only_admitted(admitted_rows)
    assert(context_count == #admitted_rows
        and #admitted_rows == math.min(#baseline, CAP),
        "context extraction escaped the cap or missed an admitted occurrence")

    local chosen, neighbor
    for _, item in ipairs(baseline) do
        if item.key == target then chosen = item end
    end
    assert(chosen, "target missing from real baseline")
    assert(chosen.ordinal <= CAP,
        "target must be inside the 12-occurrence scoring cap")
    for _, item in ipairs(baseline) do
        if item.occurrence_id ~= chosen.occurrence_id
            and item.boxes and chosen.boxes
            and item.boxes[1] and chosen.boxes[1]
            and math.abs(item.boxes[1].y - chosen.boxes[1].y) < 2 then
            neighbor = item
            break
        end
    end
    if neighbor_surface then
        assert(neighbor and neighbor.key == neighbor_surface,
            "requested real neighbor is not on the target line")
    end

    local variant = paint_candidate(chosen)
    local variant_ids = ids(variant)
    local target_survived, neighbor_survived, candidate_painted = false, false, false
    local target_gloss, neighbor_gloss
    for _, item in ipairs(variant) do
        if item.occurrence_id == chosen.occurrence_id then
            target_survived = true
            target_gloss = item.hint_text
            if item.hint_text == candidate then candidate_painted = true end
        end
        if neighbor and item.occurrence_id == neighbor.occurrence_id then
            neighbor_survived = true
            neighbor_gloss = item.hint_text
        end
    end
    local restored = restore_baseline()
    D.screenshot("03-restored")
    local restored_ids = ids(restored)
    assert(sameIds(baseline_ids, restored_ids),
        "the production overlay was not restored after removing the candidate")

    -- Real painted IDs, lookup counts and fallback behavior. A long candidate
    -- is allowed only if the real renderer actually paints it without
    -- displacing another painted occurrence.
    local target_baseline
    for _, item in ipairs(baseline) do
        if item.occurrence_id == chosen.occurrence_id then
            target_baseline = item.hint_text
        end
    end
    assert(target_baseline, "chosen baseline gloss missing")
    assert(#candidate <= MAX_HINT_BYTES,
        "candidate must fit the production byte gate so real placement is exercised")
    assert(#candidate > #target_baseline,
        "candidate must be longer than the baseline gloss")
    local changed_ids = not sameIds(baseline_ids, variant_ids)
    local fit_fallback = changed_ids or not target_survived
        or (neighbor and not neighbor_survived) or not candidate_painted
    if fit_fallback then
        -- This is the unsafe case the dispatcher must reject: either the
        -- candidate could not be painted, the target/neighbor disappeared,
        -- or a different set of occurrence IDs was painted.
        assert(changed_ids or not candidate_painted or not target_survived
            or (neighbor and not neighbor_survived),
            "fit fallback must be backed by an observed placement failure")
    end
    local after_counts = {}
    for key in pairs(baseline_counts) do
        local row = D.store:getWord(key)
        after_counts[key] = row and row.lookup_count or 0
    end
    for key, count in pairs(baseline_counts) do
        assert(after_counts[key] == count,
            "native observation changed lookup count for " .. key)
    end

    local report = {
        schema = "lexiread-wsd-native-render-v2",
        status = "observation_only",
        environment = {
            kind = "desktop",
            host = "KOReader desktop",
            runtime = _VERSION .. (jit and ("/" .. jit.version) or ""),
            physical = false,
            target_isa_parity = false,
            native_render = true,
            render_path = "production_overlay",
            measurement_evidence = "native_render",
        },
        book = D.book,
        page = page,
        target = target,
        target_occurrence_id = chosen.occurrence_id,
        neighbor = neighbor and neighbor.key or nil,
        neighbor_occurrence_id = neighbor and neighbor.occurrence_id or nil,
        candidate_gloss = candidate,
        candidate_bytes = #candidate,
        max_hint_bytes = MAX_HINT_BYTES,
        baseline = {
            painted_ids = baseline_ids,
            count = #baseline_ids,
            admitted = #admitted_rows,
            target_gloss = target_baseline,
            lookup_counts = baseline_counts,
            lookup_counts_after = after_counts,
        },
        variant = {
            painted_ids = variant_ids,
            count = #variant_ids,
            target_survived = target_survived,
            neighbor_survived = neighbor and neighbor_survived or nil,
            target_gloss = target_gloss,
            neighbor_gloss = neighbor_gloss,
            candidate_painted = candidate_painted,
        },
        restored_painted_ids = restored_ids,
        cap = CAP,
        context = {
            admitted_only = context_count,
            overflow_skipped = #baseline - #admitted_rows,
            target_bytes_valid = true,
        },
        fit = {
            changed_painted_ids = changed_ids,
            fallback_required = fit_fallback,
            baseline_restored = sameIds(baseline_ids, restored_ids),
        },
        note = "Production overlay observation only; dispatcher fallback and paired performance are not verified.",
    }
    D.writeJson(D.output, report)
    D.finish("LEXIREAD WSD NATIVE RENDER V2 OBSERVED", D.book, page,
        #baseline_ids, #admitted_rows, "fallback", fit_fallback)
end)