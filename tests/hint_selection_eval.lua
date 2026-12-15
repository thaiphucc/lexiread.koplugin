-- Render candidate policies in KOReader on pages that contain confirmed
-- sentence labels, then write the actual overlay positions for evaluate.py.
-- This probe never creates labels, lookups or review cards; it only paints.
if os.getenv("LEXIREAD_REAL_BOOK_MODE") ~= "eval" then return end
local patch_dir = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)[/\\][^/\\]+$")
local D = assert(dofile(patch_dir .. "/real_book_driver.lua"))
local UIManager = require("ui/uimanager")
local logger = require("logger")
local json = require("json")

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
    logger.err("LEXIREAD HINT EVAL FAIL", D.book, debug.traceback(tostring(err)))
    quitNow(1)
end

local function waitFor(description, seconds, check)
    for _ = 1, seconds * 10 do
        local value = check()
        if value then return value end
        coroutine.yield(0.1)
    end
    error("Timed out waiting for " .. description)
end

D.run(function()
    local targets_path = assert(os.getenv("LEXIREAD_HINT_EVAL_TARGETS"),
        "Set LEXIREAD_HINT_EVAL_TARGETS")
    local output_dir = assert(os.getenv("LEXIREAD_HINT_EVAL_OUTPUT"),
        "Set LEXIREAD_HINT_EVAL_OUTPUT")
    local policy = os.getenv("LEXIREAD_HINT_POLICY") or "advanced"
    local profile_path = os.getenv("LEXIREAD_HINT_PROFILE")
    local target_file = assert(io.open(targets_path, "rb"))
    local targets = assert(json.decode(target_file:read("*a")))
    target_file:close()

    D.open()
    D.plugin:changeSetting("overlay_enabled", 1)
    D.plugin:changeSetting("overlay_hints", 1)
    D.plugin:changeSetting("overlay_underline", 1)
    D.plugin:changeSetting("hint_position", 1)
    D.plugin:changeSetting("auto_hints", 1)
    D.plugin:changeSetting("auto_hint_min_band", 5)
    D.plugin:changeSetting("auto_hint_include_specialist", 1)
    D.plugin:changeSetting("auto_line_density", 2)
    D.plugin:changeSetting("hint_dictionary", "lexiread-hints")
    if policy == "logistic_l2" then
        assert(profile_path and profile_path ~= "", "Set LEXIREAD_HINT_PROFILE for logistic_l2")
        D.plugin.hint_profile_paths = { custom = profile_path }
        D.plugin:changeSetting("auto_hint_selection", 3)
        assert(D.plugin.auto_hints and D.plugin.hint_profile_error == nil,
            "Profile did not load: " .. tostring(D.plugin.hint_profile_error))
    elseif policy == "most_difficult" then
        D.plugin:changeSetting("auto_hint_selection", 1)
        D.plugin:changeSetting("auto_hint_min_band", 6)
    else
        D.plugin:changeSetting("auto_hint_selection", 1)
    end
    D.plugin:refreshOverlay(true)
    D.flush()

    local page_count = D.assertFullPagination():getPageCount(true)
    local layout = D.currentLayout()
    local area = D.ui.view.visible_area
    local pages = {}
    for _, target_page in ipairs(targets.pages or {}) do
        local page_number = assert(tonumber(target_page.page or target_page), "Missing target page")
        assert(page_number >= 1 and page_number <= page_count, "Target page outside book: " .. page_number)
        D.waitReader(15)
        local ok = pcall(function() D.ui.rolling:onGotoPage(page_number) end)
        if not ok then D.waitReader(15) end
        D.flush()
        D.refreshReader()
        local current = D.ui.document:getCurrentPage(true)
        if current ~= page_number then
            local xp = D.ui.document:getPageXPointer(page_number)
            pcall(function() D.ui.rolling:onGotoXPointer(xp) end)
            D.flush()
            D.refreshReader()
            current = D.ui.document:getCurrentPage(true)
        end
        assert(current == page_number, "Could not reach evaluation page " .. page_number)
        D.plugin:refreshOverlay(true)
        D.flush()
        local painted = false
        pcall(function()
            waitFor("overlay paint page " .. page_number, 5, function()
                if D.overlay and D.overlay.page and D.overlay.page.number == page_number
                    and D.overlay.rendered ~= nil and not D.overlay.failed then
                    painted = true
                    return true
                end
                D.flush()
            end)
        end)
        assert(painted, "Overlay did not paint page " .. page_number)
        local rendered = {}
        for _, item in ipairs(D.overlay.rendered or {}) do
            local word = item.word or {}
            if item.auto and item.hint_box then
                rendered[#rendered + 1] = {
                    key = word.key, text = word.text,
                    pos0 = word.pos0, pos1 = word.pos1,
                    hint = item.hint_text, painted = true,
                }
            end
        end
        local stats = D.overlay.page and D.overlay.page.stats
        pages[#pages + 1] = {
            page = page_number,
            rendered = rendered,
            stats = stats and {
                scanned = stats.scanned, eligible = stats.eligible,
                selected = stats.selected, misses = #(stats.misses or {}),
            } or nil,
        }
        logger.info("LEXIREAD HINT EVAL PAGE", D.book, policy, page_number,
            "rendered", #rendered)
        if #pages % 10 == 0 then coroutine.yield(0) end
    end
    local output = {
        schema = 1,
        kind = "hint_selection_eval",
        book = D.book,
        policy = policy,
        profile_sha256 = nil,
        settings = {
            auto_hints = 1, auto_hint_min_band = policy == "most_difficult" and 6 or 5,
            auto_hint_include_specialist = 1, auto_line_density = 2,
            auto_hint_selection = policy == "logistic_l2" and 3 or 1,
            hint_dictionary = "lexiread-hints", hint_position = 1,
        },
        layout = {
            visible_width = area.w, visible_height = area.h,
            font_size = layout.font_size, line_spacing = layout.line_spacing,
        },
        pages = pages,
    }
    D.writeJson(output_dir .. "/rendered-" .. D.book .. "-" .. policy .. ".json", output)
    logger.info("LEXIREAD HINT EVAL PASS", D.book, policy, #pages)
    D.finish("LEXIREAD HINT EVAL PASS", D.book, policy, #pages)
end)
