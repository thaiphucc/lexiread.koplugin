local Device = require("device")
local Event = require("ui/event")
local Geom = require("ui/geometry")
local ReaderUI = require("apps/reader/readerui")
local UIManager = require("ui/uimanager")
local logger = require("logger")
local output = assert(os.getenv("LEXIREAD_QUALITY_OUTPUT"))
local Context

local function waitFor(label, predicate)
    for _ = 1, 100 do
        local result = predicate()
        if result then return result end
        coroutine.yield(0.1)
    end
    error("Timed out waiting for " .. label)
end

local function widget(title)
    return waitFor(title, function()
        local top = UIManager:getTopmostVisibleWidget()
        return top and top.title == title and top
    end)
end

local function shot(name)
    UIManager:forceRePaint()
    Device.screen:shot(output .. "/" .. name .. ".png")
end

local function find(items, text)
    for _, item in ipairs(items) do
        if item.text == text then return item end
    end
    error("Missing " .. text)
end

local function button(dialog, label)
    for _, items in ipairs(dialog.buttons_table) do
        for _, item in ipairs(items) do
            if item.text == label then return item end
        end
    end
    error("Missing button " .. label)
end

local function interact(list, row, gesture)
    UIManager:forceRePaint()
    local bounds = row.dimen
    assert(list:handleEvent(Event:new("Gesture", {
        ges = gesture, pos = Geom:new{ x = bounds.x + 12, y = bounds.y + math.floor(bounds.h / 2) },
    })), "The row did not receive " .. gesture)
end

local function exactHit(document, word, Context)
    local util = require("util")
    for _, hit in ipairs(document:findAllText(word, true, 0, 50, false, 0x00FF) or {}) do
        local node = document:getTextFromXPointer(hit.start)
        local offset = tonumber(hit.start:match("%.(%d+)$"))
        if type(node) == "string" and offset then
            for byte in node:gmatch("()" .. util.UTF8_CHAR_PATTERN) do
                if offset == 0 then
                    local sample = node:sub(math.max(1, byte - 1), byte + #word)
                    if Context.hasWord(sample, word) then return hit end
                    break
                end
                offset = offset - 1
            end
        end
    end
end

local function assertBoundary(source, preview)
    local leading, trailing = preview:sub(1, #"…") == "…", preview:sub(-#"…") == "…"
    local visible = preview:gsub("^…%s*", ""):gsub("…$", "")
    local first, last = source:find(visible, 1, true)
    assert(first and (first == 1 or source:sub(first - 1, first - 1):match("%s")), preview)
    assert(last == #source or source:sub(last + 1, last + 1):match("%s"), preview)
    assert((first > 1) == leading and (last < #source) == trailing, preview)
    local source_start = source:sub(1, #"… ") == "… " and #"… " + 1 or 1
    return leading, trailing, first > source_start
end

local function run()
    local ui = waitFor("LexiRead reader", function()
        local candidate = ReaderUI.instance
        return candidate and candidate.lexiread and UIManager:getTopmostVisibleWidget() == candidate and candidate
    end)
    if os.getenv("LEXIREAD_QUALITY_NIGHT") == "1" then
        ui:handleEvent(Event:new("ToggleNightMode"))
        assert(Device.screen.night_mode, "Night mode was not applied")
    end
    local plugin = ui.lexiread
    Context = require("lexiread/context")
    if type(Context.hasWord) ~= "function" then
        logger.info("LEXIREAD QUALITY SKIP", "anchored context previews are unavailable in this plugin version")
        return
    end
    logger.info("LEXIREAD QUALITY CONFIG",
        "host=" .. tostring(os.getenv("LEXIREAD_QUALITY_HOST") or "stock"),
        "color=" .. tostring(Device.screen.isColorEnabled and Device.screen:isColorEnabled() or false),
        "night=" .. tostring(Device.screen.night_mode),
        "width=" .. tostring(Device.screen:getWidth()),
        "height=" .. tostring(Device.screen:getHeight()))
    local store = plugin:database()
    local Lookup = require("lexiread/lookup")
    local Library = require("lexiread/library")
    local title = ui.doc_props.display_title
    local words = title:find("Pride", 1, true) and {
        "fortune", "carriage", "acquaintance", "civility", "neighbourhood",
        "assembly", "gentleman", "delighted", "handsome", "agreeable", "consequence",
    } or {
        "beginning", "pictures", "conversations", "opportunity", "marmalade",
        "curious", "remarkable", "sitting", "beginning", "forgotten", "thousand",
    }
    local time = os.time{ year = 2026, month = 8, day = 3, hour = 17, min = 30 }
    local contexts = {}
    for index, word in ipairs(words) do
        local hit = assert(exactHit(ui.document, word, Context), "No exact occurrence of " .. word
            .. "; use the pinned Alice EPUB or Pride and Prejudice")
        local event = Lookup.fromInline(ui, time + index * 61, {
            text = word, pos0 = hit.start, pos1 = hit["end"],
        })
        assert(Context.hasWord(event.excerpt, word), event.excerpt)
        local event_id = assert(store:recordReadingLookup(event))
        contexts[#contexts + 1] = { id = event_id, sense = "Quality context sense for " .. word }
    end
    assert(store:importHistory({ { word = "legacy", time = time - 100, title = title } }) == 1)
    store:setSetting("contextual_sense", 2)
    for _, item in ipairs(contexts) do
        assert(store:saveLookupSense(item.id, "quality-dictionary", item.sense))
    end
    local total = #words + 1
    local summary = store:bookSummary(ui.document.file, title)
    assert(summary.lookups == total)

    require("lexiread/bookstats").show(plugin)
    local overview = widget("This book")
    find(overview.item_table, "Lookups").callback()
    local list = widget("Lookups")
    local seen, count, full, clipped, anchored, empty = {}, 0, false, false, false, false
    local target, target_event
    local leading_page
    for page = 1, list.pages do
        assert(list.page == page)
        UIManager:forceRePaint()
        for index, event in ipairs(list.events) do
            assert(not seen[event.id], "Duplicate lookup on another page")
            seen[event.id], count = true, count + 1
            local layout = list.rows[index].frame[1]
            assert(layout[1][3].text == os.date("%d %b %Y, %H:%M", event.looked_up_at))
            local visible = layout[3].text
            if event.excerpt == "" then
                assert(visible == "No reading context saved")
                empty = true
            else
                local sentence = Context.markFragment(Context.sentence(event.excerpt, event.label))
                assert(not layout[3].has_split_inside_word)
                assert(Context.hasWord(visible, event.word_key), visible)
                if visible == sentence then
                    full = true
                else
                    local leading, trailing, left_clip = assertBoundary(sentence, visible)
                    clipped = clipped or leading or trailing
                    if left_clip then
                        anchored = true
                        leading_page = leading_page or page
                    end
                end
            end
        end
        if page == 1 then shot("01-book-lookups") end
        if page == list.pages then shot("06-last-page") end
        if page < list.pages then list:onNext() end
    end
    assert(count == total and full and clipped and empty, "Expected complete, clipped, and unavailable contexts")
    assert(anchored, "The book must exercise a saved sentence with the lookup after the left clip")
    while list.page > leading_page do list:onPrevious() end
    shot("02-anchor-on-page")
    for index, event in ipairs(list.events) do
        if event.excerpt ~= "" then target, target_event = list.rows[index], event; break end
    end
    interact(list, assert(target), "hold")
    local context = widget(title)
    assert(context.text:find("Reading context", 1, true))
    assert(context.text:find("Sense in this lookup", 1, true), context.text)
    button(context, "Back").callback()
    assert(widget("Lookups") == list)
    interact(list, target, "tap")
    context = widget(title)
    assert(button(context, "Open passage"))
    shot("03-passage-options")
    button(context, "Cancel").callback()
    assert(widget("Lookups") == list and list.page == leading_page)
    list:onClose()
    assert(widget("This book") == overview)
    UIManager:close(overview)

    local tracked = assert(store:getWord(target_event.word_key))
    Library.showTimeline(plugin, tracked, 0)
    local history = widget("Lookups for " .. tracked.label)
    assert(history.rows[1].headline == title)
    assert(history.rows[1].frame[1][3].text:lower():find(tracked.key, 1, true))
    shot("04-word-history")
    history:onClose()
    Library.showProfile(plugin, tracked.key, nil, { back_text = "Back" })
    local profile = widget(tracked.label)
    assert(profile.text:find("Reading context", 1, true))
    assert(profile.text:find("Sense in latest lookup", 1, true), profile.text)
    shot("05-word-profile")
    button(profile, "Back").callback()
    local long_word = store:getWord(title:find("Pride", 1, true) and "agreeable" or "marmalade")
    local full_context = Context.markFragment(Context.sentence(store:latestExcerpt(long_word.key), long_word.label))
    assert(#full_context > 180, "Exercise the former Word Profile hard cap")
    Library.showProfile(plugin, long_word.key, nil, { back_text = "Back" })
    local long_profile = widget(long_word.label)
    local escaped = require("lexiread/richtext").escape(full_context)
    assert(long_profile.text:find(escaped, 1, true), "Scrollable Word Profile must retain the whole saved sentence")
    shot("07-long-profile")
    button(long_profile, "Back").callback()
    logger.info("LEXIREAD QUALITY PASS", "lookups, pagination, context, dates, tap, hold, cancel and profile")
end

local task = coroutine.create(run)
local function step()
    local ok, delay = coroutine.resume(task)
    if not ok then
        logger.err("LEXIREAD QUALITY FAIL", debug.traceback(task, tostring(delay)))
        pcall(shot, "00-failure")
        UIManager:quit(1)
    elseif coroutine.status(task) == "dead" then
        UIManager:quit(0)
    else
        UIManager:scheduleIn(delay, step)
    end
end
UIManager:scheduleIn(0.2, step)
