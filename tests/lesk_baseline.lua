-- Observe the exact v0.7.3 automatic gloss without integrating a scorer.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "lesk-baseline" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local Lookup
local targets_by_surface = {}
local logger = require("logger")

local function readJson(path)
    local file = assert(io.open(path, "rb"))
    local content = assert(file:read("*a"))
    file:close()
    return require("json").decode(content)
end

local manifest = readJson(assert(os.getenv("LEXIREAD_LESK_MANIFEST"), "Set LEXIREAD_LESK_MANIFEST"))
local only_case = os.getenv("LEXIREAD_LESK_CASE")
if only_case == "" then only_case = nil end
local cases = {}
for _, row in ipairs(manifest.cases or {}) do
    if row.book == D.book and (not only_case or row.candidate_id == only_case) then
        cases[#cases + 1] = row
    end
end
assert(#cases > 0, "No Lesk baseline candidates for " .. D.book)

local report = {
    schema = "lexiread-lesk-native-baseline-v1", book = D.book,
    status = "running", baseline_commit = "0ccc074b15d01125dca82e0f065cb88297e1e35b",
    cases = {},
}

local function countFor(key)
    local row = D.store:getWord(key)
    return row and row.lookup_count or 0
end

local function exactRendered(hit, seconds)
    local found
    local ok, err = pcall(D.waitFor, "exact rendered Lesk candidate", seconds or 1.5, function()
        D.refreshReader()
        for _, item in ipairs(D.overlay.rendered or {}) do
            if item.word.pos0 == hit.start and item.word.pos1 == hit["end"]
                and item.hint_box and item.hint_text then
                found = item
                return item
            end
        end
        D.flush()
    end)
    return found, ok and nil or tostring(err)
end

local function missReason(key, attempts)
    local reasons = {}
    local stats = D.overlay and D.overlay.page and D.overlay.page.stats
    for _, miss in ipairs(stats and stats.misses or {}) do
        if miss.key == key then reasons[#reasons + 1] = tostring(miss.reason) end
    end
    attempts[#attempts + 1] = reasons
    return table.concat(reasons, ",")
end

local function observe(row)
    local found = targets_by_surface[row.surface]
    if not found then
        found = D.findTargets(row.surface)
        targets_by_surface[row.surface] = found
    end
    local target = found[row.occurrence]
    if not target then
        return { rendered = false, miss_reason = string.format(
            "missing_occurrence expected=%d found=%d", row.occurrence, #found) }
    end
    local attempts = {}
    local before = countFor(row.surface)
    for _, position in ipairs({ 1, 2 }) do
        D.setHintPosition(position)
        D.gotoTarget(target.hit)
        local item, err = exactRendered(target.hit)
        if item then
            local context = Lookup.fromInline(D.ui, 0, {
                text = item.word.text, pos0 = target.hit.start, pos1 = target.hit["end"],
            })
            assert(context and type(context.excerpt) == "string" and context.excerpt ~= "",
                "Native lookup returned no context for " .. row.candidate_id)
            assert(countFor(row.surface) == before,
                "Automatic observation changed lookup count for " .. row.candidate_id)
            if row.candidate_id == "origin:insulated:1" then D.screenshot("baseline-insulated") end
            local layout = D.currentLayout()
            return {
                rendered = true, page = D.ui.document:getCurrentPage(true),
                locator = target.hit.start, end_locator = target.hit["end"],
                chapter = context.chapter, sentence = context.excerpt, target_byte = context.target_byte,
                baseline_gloss = item.hint_text, hint_position = position,
                font_size = layout.font_size, line_spacing = layout.line_spacing,
                lookup_count_unchanged = before, occurrence_attempts = attempts,
            }
        end
        attempts[#attempts + 1] = { position = position, reason = err, miss = missReason(row.surface, {}) }
    end
    assert(countFor(row.surface) == before,
        "Failed automatic observation changed lookup count for " .. row.candidate_id)
    return { rendered = false, miss_reason = "no_rendered_exact_hint",
             locator = target.hit.start, occurrence_attempts = attempts }
end

local function verifyDiagnosticContext()
    if D.book ~= "origin" then return nil end
    local hit = D.findTarget("insulated")
    D.gotoTarget(hit)
    local inline = Lookup.fromInline(D.ui, 0, { text = "insulated", pos0 = hit.start, pos1 = hit["end"] })
    local box = D.ui.document:getScreenBoxesFromPositions(hit.start, hit["end"], true)[1]
    local pos = D.center(box)
    pos.x, pos.y = pos.x + D.ui.view.state.offset.x, pos.y + D.ui.view.state.offset.y
    local before = countFor("insulated")
    local previous = D.ui.dictionary.dict_window
    assert(D.ui.highlight:onHold(nil, { ges = "hold", pos = pos }), "Diagnostic hold did not select a word")
    assert(D.ui.highlight.selected_text
        and D.ui.highlight.selected_text.text:lower() == "insulated", "Diagnostic hold selected another word")
    local manual = Lookup.fromSelection(D.ui, D.ui.dictionary, 0,
        D.ui.highlight.selected_text.text, false, D.ui.highlight)
    D.ui.highlight:onHoldRelease()
    local popup = D.popupFor("insulated", previous)
    D.assertPopupSource(popup, D.dictionary, "insulated")
    local after = countFor("insulated")
    assert(after == before + 1, "Diagnostic intentional hold did not add exactly one lookup")
    popup:onClose()
    D.ui.highlight:clear()
    D.closeToReader()
    local result = {
        inline_sentence = inline.excerpt, manual_sentence = manual and manual.excerpt or "",
        inline_locator = inline.locator, manual_locator = manual and manual.locator or "",
        context_equal = manual ~= nil and inline.excerpt == manual.excerpt,
        locator_equal = manual ~= nil and inline.locator == manual.locator,
        lookup_count_before = before, lookup_count_after = after,
    }
    logger.info("LEXIREAD LESK CONTEXT CHECK", "sentence", result.context_equal,
        "locator", result.locator_equal, "lookups", before, after)
    return result
end

D.run(function()
    D.open()
    Lookup = require("lexiread/lookup")
    for index, row in ipairs(cases) do
        local native = observe(row)
        report.cases[#report.cases + 1] = {
            candidate_id = row.candidate_id, book = row.book, lemma = row.lemma,
            surface = row.surface, occurrence = row.occurrence, native = native,
        }
        D.writeJson(D.output, report)
        logger.info("LEXIREAD LESK BASELINE CASE", index, #cases, row.candidate_id,
            native.rendered, native.baseline_gloss or native.miss_reason)
    end
    report.context_check = verifyDiagnosticContext()
    report.status = "pass"
    D.writeJson(D.output, report)
    D.finish("LEXIREAD LESK BASELINE PASS", D.book, #cases,
        "context_equal", report.context_check and report.context_check.context_equal)
end, true)
