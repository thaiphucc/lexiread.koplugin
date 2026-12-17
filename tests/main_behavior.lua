local saved = {}
local modules = {
    "ffi/blitbuffer", "datastorage", "ui/widget/infomessage", "device", "ffi/util",
    "ui/trapper", "ui/uimanager", "ui/widget/container/widgetcontainer",
    "libs/libkoreader-lfs", "logger", "gettext", "lexiread/compat",
    "lexiread/definitions", "lexiread/history", "lexiread/hints", "lexiread/hub",
    "lexiread/library", "lexiread/lookup", "lexiread/navigation", "lexiread/overlay",
    "lexiread/schedule", "lexiread/store", "lexiread/words", "lexiread/hint_quality",
    "lexiread/word_labels",
}
for name_index, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local function class()
    local value = {}
    value.__index = value
    function value:extend(child)
        child = child or {}
        child.__index = child
        return setmetatable(child, { __index = value })
    end
    return value
end

local word_labels = {}
function word_labels.open() return word_labels end
function word_labels:lookup(surface)
    if surface == "insulated" then return { canonical = "insulate", band = 5, specialist = 0 } end
    if surface == "ubiquitous" then return { canonical = "ubiquitous", band = 6, specialist = 0 } end
    if surface == "conundrum" then return { canonical = "conundrum", band = 6, specialist = 0 } end
    if surface == "rip" then return { canonical = "rip", band = 6, specialist = 0 } end
    if surface == "core" then return { canonical = "core", band = 4, specialist = 0 } end
    if surface == "argument" then return { canonical = "argument", band = 6, specialist = 0 } end
    if surface == "adrenaline" then return nil end
end
function word_labels:close() end
package.loaded["lexiread/word_labels"] = word_labels

local hint_setting = "lexiread-hints"
local dictionary_hint = "a reason for a claim"
local bundled_hint = "a reason for a claim / a disagreement"
local calls = {}
local settings = {}
local hints = { SOURCE = "lexiread-hints" }
function hints.lookup(key)
    calls.lookup = (calls.lookup or 0) + 1
    if key == "argument" then return bundled_hint end
    if key == "conundrum" then return "a confusing problem or puzzle" end
    if key == "analysis" then return "a detailed examination" end
    if key == "adrenaline" then return "a body-speeding hormone" end
    if key == "insulate" then return "cover to block heat or sound" end
    if key == "ubiquitous" then return "present almost everywhere" end
    if key == "rip" then return "a tear or sudden pull" end
    if key == "distribution" then return "the act of distributing" end
end
function hints.close() end
local hub = { shown = 0 }
function hub.show(plugin) hub.shown = hub.shown + 1; return true end
local hub_items = {}
function hub.showItems(_, _, items) hub_items = items end

package.loaded["ffi/blitbuffer"] = {}
package.loaded["datastorage"] = { getSettingsDir = function() return "/tmp" end }
package.loaded["ui/widget/infomessage"] = { new = function(_, opts) return opts end }
package.loaded["device"] = { screen = { scaleBySize = function(_, n) return n end } }
package.loaded["ffi/util"] = { template = function(format, ...)
    local values = { ... }
    return (format:gsub("%%(%d+)", function(index)
        return tostring(values[tonumber(index)] or "")
    end))
end }
package.loaded["ui/trapper"] = { wrap = function(_, fn) return fn() end }
package.loaded["ui/uimanager"] = {
    show = function() end,
    close = function() end,
    getTopmostVisibleWidget = function() return nil end,
    nextTick = function(_, fn) return fn() end,
    scheduleIn = function(_, _, fn) return fn() end,
    setDirty = function() end,
}
package.loaded["ui/widget/container/widgetcontainer"] = { extend = function(_, child) return class():extend(child) end }
package.loaded["libs/libkoreader-lfs"] = {}
package.loaded["logger"] = { warn = function() end }
package.loaded["gettext"] = setmetatable({ ngettext = function(one) return one end }, {
    __call = function(_, text) return text end,
})
package.loaded["lexiread/compat"] = {}
package.loaded["lexiread/hint_quality"] = {
    code = function(word, text)
        if word == "argument" and text == "the act of arguing" then
            return "E_DERIVATIONAL_CIRCULARITY"
        end
    end,
}
package.loaded["lexiread/definitions"] = {
    conciseHint = function(text)
        if not text or text == "" or text:find("%.%.%.$") or text:find("…$") then return end
        return #text <= 72 and text or nil
    end,
    find = function() end,
    selectSense = function() return nil end,
}
package.loaded["lexiread/history"] = {}
package.loaded["lexiread/hints"] = hints
package.loaded["lexiread/hub"] = hub
package.loaded["lexiread/library"] = {}
package.loaded["lexiread/lookup"] = {}
local overlay_state = {}
package.loaded["lexiread/overlay"] = {
    new = function()
        return {
            configure = function(_, enabled, style, eligible, hint_position, automatic)
                overlay_state.enabled = enabled
                overlay_state.style = style
                overlay_state.eligible = eligible
                overlay_state.hint_position = hint_position
                overlay_state.automatic = automatic
            end,
        }
    end,
}
package.loaded["lexiread/schedule"] = { startOfDay = function(t) return t end, NEW_PER_DAY = 20 }
package.loaded["lexiread/store"] = {}

local root = arg and arg[1] or "."
local LexiRead = dofile(root .. "/lexiread.koplugin/main.lua")
local store = {}
function store:getSetting(key)
    if key == "hint_dictionary" then return hint_setting end
    if key == "lookup_threshold" then return 3 end
    return settings[key]
end
function store:setSetting(key, value)
    calls.setting = { key = key, value = value }
    settings[key] = value
    if key == "hint_dictionary" then hint_setting = value end
end
function store:wordHint(key, source)
    if source == "lexiread-hints" then return bundled_hint end
    return dictionary_hint
end
local word_status = "tracked"
local hint_requested = 0
function store:getWord(key)
    return { key = key, status = word_status, lookup_count = 3, hint_requested = hint_requested }
end
function store:saveDefinition(key, source, definition, hint)
    calls.saved = { key = key, source = source, definition = definition, hint = hint }
end
function store:createEligibleCards(...) calls.cards = { ... } end
function store:query(...)
    return { { key = "argument" } }
end
function store:eligible()
    return { argument = true }
end
function store:requestedHints() return {} end
local plugin = setmetatable({
    store = store,
    dictionary = { enabled_dict_names = { "en-en" } },
    database = function(self) return self.store end,
}, { __index = LexiRead })

hint_setting = "en-en"
dictionary_hint = "argument..."
local hint, source = plugin:hintFor("argument")
assert(hint == nil and source == nil,
    "A cached invalid hint must not silently switch to another source")
hint_setting = "lexiread-hints"
hint, source = plugin:hintFor("argument")
assert(hint == bundled_hint and source == "lexiread-hints")

hint_setting = nil
plugin:hintDictionary()
assert(hint_setting == "lexiread-hints", "The bundled glossary must be the default")

hint_setting = "lexiread-hints"
hint_setting = "lexiread-hints"
calls = {}
plugin:saveBundledDefinitions("argument")
assert(calls.saved and calls.saved.key == "argument" and calls.saved.source == "lexiread-hints",
    "The per-lookup path must persist the bundled definition")

hint_setting = "lexiread-hints"
calls = {}
plugin:createCards("argument")
assert(calls.cards and calls.cards[4] == "argument",
    "The per-lookup path must create cards only for that word")

hint_setting = "lexiread-hints"
calls = {}
plugin.overlay = package.loaded["lexiread/overlay"].new()
plugin.ui = { dialog = {} }
plugin.threshold = 3
plugin:refreshOverlay()
assert(overlay_state.eligible.argument == bundled_hint,
    "The bundled hint must be used when selected")
assert(overlay_state.automatic and overlay_state.automatic.lookup("ubiquitous"),
    "A label candidate must be available without lookup history")
assert(overlay_state.automatic.lookup("insulated").canonical == "insulate",
    "Automatic alias must resolve to the OEWN canonical")
assert(plugin:hintFor("argument") == bundled_hint)
local alias_hint, alias_source = plugin:hintFor("insulated")
assert(plugin:autoHintFor("rip"))
assert(not plugin.auto_hints.lookup("rip", "RIP"), "An initialism must not get the common-word hint")
do
    local native = { dict = "en-en", definition = "another entry" }
    local fail_lookup = false
    local defer_lookup = false
    local deferred_close
    local dictionary
    dictionary = {
        enabled_dict_names = { "en-en" },
        addToDictButtons = function() end,
        onLookupWord = function(_, word, _, boxes, _, link, close_callback)
            if fail_lookup then error("lookup failure") end
            if defer_lookup then
                deferred_close = close_callback
                return true
            end
            return dictionary:showDict(word, { native }, boxes, link, close_callback)
        end,
        showDict = function(_, word, results)
            return { word = word, results = results }
        end,
    }
    package.loaded["lexiread/compat"].keepZenDictionaryButtons = function() end
    local captured_context
    plugin.cacheDefinition = function(_, _, _, context) captured_context = context end
    plugin:attachDictionary(dictionary)
    local popup = dictionary:showDict("May", { native })
    assert(popup.results[1].dict == "lexiread-hints"
        and popup.results[1].definition == "the month between April and June",
        "Exact-case month result must precede an ambiguous StarDict match")
    assert(popup.results[2] == native, "Native dictionary results must remain available")
    popup = dictionary:showDict("may", { native })
    assert(#popup.results == 1 and popup.results[1] == native,
        "Lowercase may must not receive the month result")
    popup = dictionary:showDict("RIP", { native })
    assert(#popup.results == 1 and popup.results[1] == native,
        "An unverified initialism must not invent a bundled definition")
    plugin.current_lookup_event = { id = 88, key = "may", excerpt = "The month began." }
    popup = dictionary:showDict("May", { native })
    assert(captured_context and captured_context.id == 88,
        "Popup lookup must receive the current lookup event context")
    assert(plugin.current_lookup_event == nil,
        "The occurrence context must be consumed once by the popup")
    captured_context = nil
    plugin.current_lookup_event = { id = 89, key = "may", excerpt = "stale", inline = false }
    dictionary:onLookupWord("May", true, nil)
    assert(captured_context == nil and plugin.current_lookup_event == nil,
        "A stale selection context must be cleared even without a popup")
    captured_context = nil
    local old_create, old_update = plugin.createCards, plugin.updateMark
    local old_record = store.recordReadingLookup
    plugin.createCards = function() end
    plugin.updateMark = function() end
    store.recordReadingLookup = function() return 91 end
    plugin:trackLookup({ word = "May", excerpt = "The month began." }, true)
    assert(plugin.current_lookup_event and plugin.current_lookup_event.inline)
    dictionary:onLookupWord("May", true, nil)
    assert(captured_context and captured_context.id == 91
        and captured_context.excerpt == "The month began.",
        "Inline lookup must keep and consume its own occurrence context")
    assert(plugin.current_lookup_event == nil)
    store.recordReadingLookup = function() return 92 end
    plugin:trackLookup({ word = "May", excerpt = "The month began." }, true)
    fail_lookup = true
    local ok, err = pcall(dictionary.onLookupWord, dictionary, "May", true, nil)
    fail_lookup = false
    assert(not ok and tostring(err):find("lookup failure", 1, true))
    assert(plugin.current_lookup_event == nil,
        "An exception from the original lookup must clear the occurrence context")

    local Lookup = require("lexiread/lookup")
    local old_from_selection = Lookup.fromSelection
    local old_ui = plugin.ui
    local selection_excerpt = "The month began."
    Lookup.fromSelection = function()
        return {
            word = "May", time = 120, path = "/b.epub", title = "Book",
            excerpt = selection_excerpt,
        }
    end
    local highlight = {}
    plugin.ui = { highlight = highlight, document = { file = "/b.epub" },
        doc_props = { display_title = "Book" } }
    store.recordReadingLookup = function() return 96 end
    defer_lookup = true
    captured_context = nil
    dictionary:onLookupWord("May", true, nil, highlight)
    assert(captured_context == nil and plugin.current_lookup_event
        and plugin.current_lookup_event.id == 96,
        "An async lookup must keep occurrence context until showDict")
    local close_96 = deferred_close
    dictionary:showDict("May", { native }, nil, nil, close_96)
    assert(captured_context and captured_context.id == 96,
        "Deferred showDict must consume the async lookup context")
    assert(plugin.current_lookup_event == nil,
        "Deferred showDict must consume the occurrence context once")

    local next_id = 100
    store.recordReadingLookup = function()
        next_id = next_id + 1
        return next_id
    end
    defer_lookup = true
    local boxes_a, boxes_b = {}, {}
    local highlight_a, highlight_b = {}, {}
    selection_excerpt = "First context."
    plugin.ui.highlight = highlight_a
    dictionary:onLookupWord("May", true, boxes_a, highlight_a)
    local close_a = deferred_close
    selection_excerpt = "Second context."
    plugin.ui.highlight = highlight_b
    dictionary:onLookupWord("May", true, boxes_b, highlight_b)
    local close_b = deferred_close
    assert(plugin.current_lookup_event and plugin.current_lookup_event.id == 102,
        "The newest async lookup context should remain current")
    captured_context = nil
    dictionary:showDict("May", { native }, boxes_b, nil, close_b)
    assert(captured_context and captured_context.id == 102
        and captured_context.excerpt == "Second context.",
        "An out-of-order result must consume its own lookup context")
    captured_context = nil
    dictionary:showDict("May", { native }, boxes_a, nil, close_a)
    assert(captured_context and captured_context.id == 101
        and captured_context.excerpt == "First context.",
        "The earlier async result must still consume its own context")
    assert(plugin.current_lookup_event == nil,
        "All matched async contexts must be consumed")

    local shared_boxes = {}
    next_id = 103
    plugin.ui.highlight = highlight_a
    selection_excerpt = "Cancelled context."
    dictionary:onLookupWord("May", true, shared_boxes, highlight_a)
    local close_first = deferred_close
    selection_excerpt = "Reused context."
    dictionary:onLookupWord("May", true, shared_boxes, highlight_a)
    local close_second = deferred_close
    captured_context = "sentinel"
    dictionary:showDict("May", { native }, shared_boxes)
    assert(captured_context == nil,
        "An ambiguous reused lookup token without invocation token must fall back")
    captured_context = nil
    dictionary:showDict("May", { native }, shared_boxes, nil, close_second)
    assert(captured_context and captured_context.id == 105
        and captured_context.excerpt == "Reused context.",
        "The second invocation token must consume its own context")
    captured_context = nil
    dictionary:showDict("May", { native }, shared_boxes, nil, close_first)
    assert(captured_context and captured_context.id == 104
        and captured_context.excerpt == "Cancelled context.",
        "The first invocation token must still consume its own context")
    assert(plugin.current_lookup_event == nil,
        "All reused-token contexts must be consumed")

    local retry_boxes = {}
    next_id = 105
    plugin.ui.highlight = highlight_a
    selection_excerpt = "Preset retry context."
    dictionary:onLookupWord("May", true, retry_boxes, highlight_a)
    local preset_close = function() end
    dictionary:onLookupWord("May", true, retry_boxes, nil, nil, preset_close)
    assert(deferred_close == preset_close,
        "Preset retry must propagate its replacement close callback")
    captured_context = nil
    dictionary:showDict("May", { native }, retry_boxes, nil, preset_close)
    assert(captured_context and captured_context.id == 106
        and captured_context.excerpt == "Preset retry context.",
        "A preset retry with a new close callback must consume the unique pending context")
    assert(plugin.current_lookup_event == nil,
        "Preset retry must consume the occurrence context once")

    defer_lookup = false
    captured_context = "sentinel"
    plugin.current_lookup_event = {
        id = 97, key = "may", excerpt = "old", inline = false, fresh = false,
    }
    dictionary:onLookupWord("May", true, nil)
    assert(captured_context == nil and plugin.current_lookup_event == nil,
        "A stale pending context must be cleared before the next lookup")
    captured_context = "sentinel"
    plugin.current_lookup_event = {
        id = 99, key = "may", excerpt = "old inline", inline = true,
    }
    dictionary:onLookupWord("May", true, nil)
    assert(captured_context == nil and plugin.current_lookup_event == nil,
        "A stale inline context must not leak into another lookup")
    Lookup.fromSelection = old_from_selection
    plugin.ui = old_ui
    plugin.createCards, plugin.updateMark = old_create, old_update
    store.recordReadingLookup = old_record
    plugin.cacheDefinition = nil
end
assert(alias_hint == "cover to block heat or sound" and alias_source == "lexiread-hints",
    "Manual hints must fall back to the canonical label form")
assert(plugin:requestedHintFor("insulated") == "cover to block heat or sound",
    "Explicit hint requests must use the canonical label form")
assert(plugin:hintFor("insulated") == "cover to block heat or sound",
    "Manual aliases must keep the canonical hint")
hint_setting = "en-en"
dictionary_hint = nil
plugin.auto_hints = nil
assert(plugin:buildAutoHints(), "Automatic hints must build with another definition source")
local fallback = assert(plugin:autoHintFor("ubiquitous"),
    "An untracked word must fall back to the bundled concise glossary")
assert(fallback ~= "", "An eligible word must have a concise hint")
assert(not plugin:autoHintFor("adrenaline"),
    "An open gloss must not make a word with no label row automatic")
assert(plugin:autoHintFor("conundrum"),
    "A labelled word with a gloss must now be automatic")
local original_open = word_labels.open
word_labels.open = function() return nil end
plugin.plugin_root = root .. "/tests/fixtures/nonexistent-plugin"
plugin.word_labels = nil
assert(not plugin:buildAutoHints() and not plugin:autoHintFor("ubiquitous"),
    "Missing word labels must disable automatic hints")
word_labels.open = original_open
plugin.plugin_root = nil
plugin.word_labels = nil
assert(plugin:buildAutoHints(), "Automatic hints recover when labels are available")
assert(plugin:requestedHintFor("adrenaline") == "a body-speeding hormone",
    "The same word must still be available to an explicit hint request")
plugin.plugin_root = nil
plugin.word_labels = nil
plugin.auto_hints = nil
hint_setting = "lexiread-hints"
hint_setting = "en-en"
dictionary_hint = "a reason for a claim"
plugin.overlay = package.loaded["lexiread/overlay"].new()
plugin:refreshOverlay()
assert(overlay_state.eligible.argument == "a reason for a claim",
    "A valid selected-dictionary hint must be used")
assert(plugin:hintFor("argument") == "a reason for a claim")
dictionary_hint = "argument..."
plugin.overlay = package.loaded["lexiread/overlay"].new()
plugin:refreshOverlay()
assert(overlay_state.eligible.argument == true,
    "An invalid selected-dictionary hint must keep only the word mark")
assert(plugin:hintFor("argument") == nil)
hint_setting = "lexiread-hints"
plugin.dictionary = { rawSdcv = function() error("bundled source must not call rawSdcv") end }
plugin:prepareDefinitions()
assert(calls.lookup and calls.lookup > 0, "Opening with the bundled source must backfill without rawSdcv")

do
    hint_setting = "en-en"
    plugin.dictionary = {
        enabled_dict_names = { "en-en" },
        rawSdcv = function() return false, {{ { dict = "en-en" } }} end,
    }
    local old_find = package.loaded["lexiread/definitions"].find
    package.loaded["lexiread/definitions"].find = function() return "a reason", "a reason", "the full entry" end
    function store:missingDefinitions() return {{ key = "argument", label = "argument" }} end
    function store:transaction(callback) return callback() end
    plugin.ui = { dialog = {} }
    package.loaded["ui/uimanager"].setDirty = function() end
    local notice
    plugin.notify = function(_, message) notice = message end
    plugin:prepareDefinitions(true)
    assert(calls.saved and calls.saved.source == "en-en")
    assert(notice and notice:find("1 hint", 1, true), "Manual build must report what it added")
    package.loaded["lexiread/definitions"].find = old_find
    plugin.notify = nil
end

do
    local review_source = "Second English dictionary"
    hint_setting = "en-en"
    plugin.dictionary = {
        enabled_dict_names = { "en-en", review_source },
        rawSdcv = function(_, words, sources)
            assert(words[1] == "argument" and #sources == 1)
            return false, { { { dict = sources[1] } } }
        end,
    }
    local entries = {}
    local save = store.saveDefinition
    store.saveDefinition = function(_, key, source, definition, hint, entry)
        assert(key == "argument")
        entries[source] = { definition = definition, hint = hint, entry = entry }
    end
    local word_hint = store.wordHint
    store.wordHint = function(_, _, source) return entries[source] and entries[source].hint end
    local find = package.loaded["lexiread/definitions"].find
    package.loaded["lexiread/definitions"].find = function(results, source)
        for _, result in ipairs(results) do
            if result.dict == source then
                return "a definition", "a short meaning", "A complete entry from " .. source
            end
        end
    end
    plugin:changeSetting("review_dictionary", review_source)
    assert(entries[review_source] and entries[review_source].entry == "A complete entry from " .. review_source,
        "Selecting a Review source must backfill full definitions for existing cards")
    assert(plugin:hintFor("argument") == "a short meaning",
        "Backfill must also resolve the configured on-page dictionary")

    entries = {}
    plugin:cacheDefinition("argument", { { dict = review_source }, { dict = "en-en" } })
    assert(entries[review_source] and entries[review_source].entry,
        "The lookup must save the selected Review source")
    assert(plugin:hintFor("argument") == "a short meaning",
        "The same lookup must preserve the short definition from the on-page source")
    local occurrences = {}
    store.saveLookupSense = function(_, event_id, source, sense)
        occurrences[#occurrences + 1] = { event_id = event_id, source = source, sense = sense }
        return true
    end
    local select_sense = package.loaded["lexiread/definitions"].selectSense
    package.loaded["lexiread/definitions"].selectSense = function(_, source, word, context)
        if word == "argument" and context == "the act of arguing" then
            return { text = "occurrence sense from " .. source }
        end
    end
    occurrences = {}
    settings.contextual_sense = nil
    plugin:cacheDefinition("argument", { { dict = review_source }, { dict = "en-en" } }, {
        id = 77, key = "argument", excerpt = "the act of arguing",
    })
    assert(#occurrences == 0, "Contextual sense must be off by default")
    settings.contextual_sense = 2
    plugin:cacheDefinition("argument", { { dict = review_source }, { dict = "en-en" } }, {
        id = 77, key = "argument", excerpt = "the act of arguing",
    })
    assert(#occurrences == 2 and occurrences[1].event_id == 77
        and occurrences[1].sense == "occurrence sense from " .. review_source
        and occurrences[2].source == "en-en",
        "A matching lookup context must store per-occurrence senses only")
    occurrences = {}
    plugin:cacheDefinition("argument", { { dict = review_source }, { dict = "en-en" } }, {
        id = 77, key = "other", excerpt = "the act of arguing",
    })
    assert(#occurrences == 0, "A stale or mismatched context must not store a sense")
    occurrences = {}
    plugin:cacheDefinition("argument", { { dict = review_source }, { dict = "en-en" } })
    assert(#occurrences == 0, "Lookup without an occurrence must keep word-level fallback")
    store.saveLookupSense = nil
    package.loaded["lexiread/definitions"].selectSense = select_sense
    settings.contextual_sense = nil
    store.saveDefinition, store.wordHint = save, word_hint
    package.loaded["lexiread/definitions"].find = find
    settings.review_dictionary = nil
    hint_setting = "lexiread-hints"
end

local items = {}
plugin.menuState = function() return { due = 0, waiting = 0, words = 0, has_document = false } end
plugin:addToMainMenu(items)
assert(items.lexiread and items.lexiread.sub_item_table_func, "The native LexiRead entry must open a submenu")
local sections = items.lexiread.sub_item_table_func()
assert(sections[1].id == "review" and sections[2].id == "review_settings" and sections[4].id == "book")
assert(sections[5].sub_item_table_func and sections[6].sub_item_table_func and sections[7].sub_item_table_func,
    "Submenus must be created lazily when opened")
assert(hub.shown == 0, "The native menu must not open a floating dialog")
local wordwise = sections[5].sub_item_table_func()
local auto
local contextual
for _, row in ipairs(wordwise) do
    if row.id == "auto" then auto = row end
    if row.id == "contextual_sense" then contextual = row end
end
assert(auto, "Automatic hints group missing from Word Wise")
assert(contextual and contextual.text == "Contextual sense", "Contextual sense row missing from Word Wise")
assert(contextual.sub_item_table[1].checked_func(), "Contextual sense must default to Off")
contextual.sub_item_table[2].callback()
assert(settings.contextual_sense == 2, "Contextual sense must store the option index")
assert(contextual.text_func():find("Show in lookup details", 1, true))
contextual.sub_item_table[1].callback()
assert(settings.contextual_sense == 1 and contextual.sub_item_table[1].checked_func())
settings.contextual_sense = nil
assert(auto.text_func():find("Advanced", 1, true), auto.text_func())
local function autoItem(id)
    for _, item in ipairs(auto.sub_item_table) do
        if item.id == id then return item end
    end
end
local autoShow = assert(autoItem("auto_show"), "Show automatic hints missing")
assert(autoShow.checked_func() == true)
local difficulty = assert(autoItem("auto_hint_min_band"))
assert(difficulty.text_func():find("Word difficulty", 1, true))
settings.auto_hint_min_band = 6
assert(auto.text_func():find("Most difficult", 1, true))
assert(difficulty.text_func():find("Most difficult", 1, true))
assert(difficulty.sub_item_table[6].checked_func())
difficulty.sub_item_table[4].callback()
assert(plugin:autoHintSettings().min_band == 4 and difficulty.sub_item_table[4].checked_func())
difficulty.sub_item_table[3].callback()
assert(plugin:autoHintSettings().min_band == 3 and overlay_state.automatic.lookup("core"),
    "B1 and harder must admit a band-4 word after the menu selection")
difficulty.sub_item_table[5].callback()
assert(plugin:autoHintSettings().min_band == 5 and not overlay_state.automatic.lookup("core"),
    "Advanced must remove the band-4 automatic candidate after refresh")
assert(overlay_state.automatic.lookup("conundrum"),
    "Raising the threshold must preserve an eligible band-6 candidate")
local density = assert(autoItem("auto_line_density"))
assert(density.sub_item_table[2].checked_func(), "Two hints per line is the default")
density.sub_item_table[1].callback()
assert(plugin:autoHintSettings().line_density == 1 and density.sub_item_table[1].checked_func())
local specialist = assert(autoItem("auto_hint_include_specialist"))
assert(specialist.checked_func())
specialist.callback()
assert(plugin:autoHintSettings().include_specialist == 0)
specialist.callback()
settings.auto_hint_min_band = nil
settings.auto_line_density = nil
autoShow.callback()
assert(autoShow.checked_func() == false)
assert(auto.text_func():find("Off", 1, true), auto.text_func())

-- Review settings must store option indexes, not values. Defaults map to the
-- original behavior, and each callback must resolve to its concrete value.
local review_settings = plugin:reviewSettings()
assert(review_settings.new_per_day == 20, "Default new-card limit must stay 20")
assert(review_settings.retention == 0.90, "Default retention must stay 90%")
assert(review_settings.max_interval == 36500, "Default interval cap must stay 100 years")
assert(review_settings.again_seconds == 600, "Default Again delay must stay 10 minutes")
assert(review_settings.undo_depth == 1, "Default undo depth must stay 1")
local review_menu = sections[2].sub_item_table_func()
local daily = assert(review_menu[1])
assert(daily.text == "Daily plan")
local new_limit = daily.sub_item_table[1]
assert(new_limit.text == "New words per day")
new_limit.sub_item_table[7].callback()
assert(settings.review_new_per_day == 7, "The 20/day option stores its index")
assert(plugin:reviewSettings().new_per_day == 20, "The index resolves to 20")
new_limit.sub_item_table[1].callback()
assert(plugin:reviewSettings().new_per_day == 0, "Off resolves to zero")
new_limit.sub_item_table[11].callback()
assert(plugin:reviewSettings().new_per_day == -1, "No limit resolves to -1")
new_limit.sub_item_table[7].callback()
local answer = assert(review_menu[2])
local hint_toggle
for _, item in ipairs(answer.sub_item_table) do
    if item.help_title == "Hint above answer" then hint_toggle = item end
end
assert(hint_toggle, "Hint above answer toggle missing")
assert(hint_toggle.checked_func() == false, "Hint above answer must default to off")
hint_toggle.callback()
assert(hint_toggle.checked_func() == true, "One tap must enable the hint")
assert(plugin:reviewSettings().show_hint == 1)
hint_toggle.callback()
assert(hint_toggle.checked_func() == false, "A second tap must disable it")
local intervals = assert(review_menu[3])
local retention_item = intervals.sub_item_table[1]
retention_item.sub_item_table[1].callback()
assert(plugin:reviewSettings().retention == 0.80, "Retention stores an index and resolves to 80%")
local session_group = assert(review_menu[4])
local undo_item = session_group.sub_item_table[1]
undo_item.sub_item_table[3].callback()
assert(plugin:reviewSettings().undo_depth == 3, "Undo depth resolves to 3")
assert(daily.help_text and daily.help_text:find("Control how many", 1, true),
    "Review groups must expose native long-press help")
assert(undo_item.help_text and undo_item.help_text:find("undo", 1, true),
    "Review setting rows must expose native long-press help")
local history_items = sections[6].sub_item_table_func()
assert(history_items[1].help_text and history_items[1].help_text:find("Import words", 1, true),
    "History rows must expose native long-press help")

-- Known/hidden suppression must invalidate an automatic hint even when the
-- manual marker did not change.
plugin.overlay = package.loaded["lexiread/overlay"].new()
plugin.overlay.enabled = true
plugin.overlay.eligible = {}
plugin.overlay.requested = {}
plugin.overlay.auto_disabled = {}
local resets = 0
plugin.overlay.resetLayout = function() resets = resets + 1 end
plugin.threshold = 3
plugin:updateMark("argument", false)
word_status = "known"
plugin:updateMark("argument", false)
assert(plugin.overlay.auto_disabled.argument == true, "Known word must suppress automatic hints")
assert(resets >= 2, "Changing automatic suppression must invalidate the painted page")
word_status = "tracked"
plugin:updateMark("argument", false)
local before_request = resets
hint_requested = 1
plugin:updateMark("argument", false)
assert(plugin.overlay.requested.argument and resets > before_request,
    "Requesting an existing mark must refresh precedence even when its gloss is unchanged")
hint_requested = 0

-- The hint-source label must be user-facing, not the internal setting key.
hint_setting = "lexiread-hints"
assert(plugin:hintDictionaryLabel() == "LexiRead glossary (built in)")

-- Back returns to the native LexiRead submenu, not the root Tools tab.
do
    local target = { id = "lexiread", text = "LexiRead" }
    local opened
    local container = {
        tab_item_table = { { target } },
        bar = { switchToTab = function(_, tab) opened = { tab = tab } end },
        switchMenuTab = function(_, tab) opened.tab = tab end,
        openMenu = function(_, path, animate) opened.path, opened.animate = path, animate end,
    }
    local menu = {
        menu_items = { lexiread = target },
        tab_item_table = { { target } },
        onShowMenu = function(self) self.menu_container = { container } end,
    }
    plugin.ui = { menu = menu }
    assert(plugin:showLexiReadMenu() == container)
    assert(opened.tab == 1 and opened.path == "1.1" and opened.animate == false)
    assert(hub.shown == 0, "Native Back must not use the floating fallback")
end

do
    local launcher = { title = "LexiRead", item_table = { { id = "book" } } }
    local menu_closed = false
    local menu = {
        menu_items = { lexiread = { id = "lexiread" } },
        tab_item_table = { { { id = "settings" } } },
        menu_container = { {} },
        onShowMenu = function() error("ZenOS Back must not open the stock root menu") end,
        onCloseReaderMenu = function() menu_closed = true end,
    }
    local scanner = { SUBMENU = "__menu_submenu", resolve = function(key, method)
        assert(key == "lexiread" and method == "__menu_submenu")
        return function() return launcher end
    end }
    local saved_scanner = package.loaded["modules/menu/app_launcher/plugin_scan"]
    package.loaded["modules/menu/app_launcher/plugin_scan"] = scanner
    plugin.ui = { menu = menu }
    assert(plugin:showLexiReadMenu() == launcher)
    assert(menu_closed, "The stock menu must close before the ZenOS launcher opens")
    assert(hub.shown == 0, "ZenOS must not fall back to the stock floating menu")
    package.loaded["modules/menu/app_launcher/plugin_scan"] = saved_scanner
end

plugin.ui = nil
assert(plugin:showLexiReadMenu() == true)
assert(hub.shown == 1, "No native menu API must retain the Hub fallback")

-- Experimental word-selection profile: native option indexes, mandatory
-- classify exclusions, model scoring, broken-profile fallback, and cache
-- refresh through the menu callback path.
do
    local HintSelection = require("lexiread/hint_selection")
    local json = require("json")
    local selectionItem = assert(autoItem("auto_hint_selection"),
        "Word selection row missing from Automatic hints")
    assert(selectionItem.text_func():find("Off", 1, true), selectionItem.text_func())
    assert(selectionItem.sub_item_table[1].checked_func(), "Off must be the default option")
    assert(selectionItem.sub_item_table[2].text == "Experimental profile")
    assert(selectionItem.sub_item_table[3].text == "Custom profile")
    assert(selectionItem.help_text and selectionItem.help_text:find("profile", 1, true))
    hint_setting = "lexiread-hints"
    settings.auto_hints = 1
    settings.overlay_hints = 1
    settings.overlay_enabled = 1
    plugin.ui = { dialog = {} }
    plugin.overlay = package.loaded["lexiread/overlay"].new()
    plugin:refreshOverlay()
    local off_record = overlay_state.automatic.lookup("ubiquitous")
    assert(off_record and off_record.score == nil, "Off must keep old rules without a model score")

    local function writeProfile(path, payload)
        local handle = assert(io.open(path, "wb"))
        handle:write(type(payload) == "string" and payload or json.encode(payload))
        handle:close()
    end
    local function profile(intercept, threshold)
        return {
            schema = 1, kind = "logistic_l2", version = "main-behavior-v1",
            feature_order = HintSelection.FEATURE_ORDER,
            mean = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },
            scale = { 1, 1, 1, 1, 1, 1, 1, 1, 1, 1 },
            weights = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },
            intercept = intercept, threshold = threshold or 0.5,
        }
    end
    local accept_path = os.tmpname()
    local reject_path = os.tmpname()
    local broken_path = os.tmpname()
    writeProfile(accept_path, profile(5))
    writeProfile(reject_path, profile(-5))
    writeProfile(broken_path, "{ not json")
    plugin.hint_profile_paths = { custom = accept_path, experimental = accept_path }
    local notices = {}
    plugin.notify = function(_, message) notices[#notices + 1] = message end

    -- Callback path stores the option index and resolves the profile score.
    selectionItem.sub_item_table[3].callback()
    assert(settings.auto_hint_selection == 3, "Menu must store the option index")
    assert(selectionItem.sub_item_table[3].checked_func())
    assert(plugin:autoHintSettings().selection == "custom")
    local accepted = overlay_state.automatic.lookup("ubiquitous")
    assert(accepted and accepted.score and accepted.score > 0.9,
        "Custom profile must produce a finite model score through the menu path")
    -- Word difficulty and specialist settings remain mandatory even with a
    -- model score that would accept everything.
    assert(overlay_state.automatic.lookup("core") == nil,
        "Word difficulty must still block a below-threshold row")
    assert(overlay_state.automatic.lookup("argument") == nil,
        "Known/hidden suppression must still block the row before the model")
    assert(overlay_state.automatic.lookup("adrenaline") == nil,
        "A missing label row cannot be scored or hinted")
    assert(plugin:autoHintFor("ubiquitous") ~= nil)
    assert(store:getWord("argument") ~= nil)

    -- Rejecting profile filters all candidates after classify.
    plugin.hint_profile_paths.custom = reject_path
    settings.auto_hint_selection = 3
    plugin:refreshOverlay()
    assert(overlay_state.automatic.lookup("ubiquitous") == nil,
        "A rejecting profile must filter classified candidates")
    assert(plugin.hint_profile_error == nil)

    -- Broken profile reports clearly and falls back to the old rules.
    notices = {}
    plugin.hint_profile_paths.custom = broken_path
    plugin:changeSetting("auto_hint_selection", 1)
    plugin:changeSetting("auto_hint_selection", 3)
    assert(plugin.hint_profile_error == "profile_json", tostring(plugin.hint_profile_error))
    assert(#notices >= 1 and notices[#notices]:find("standard rules", 1, true),
        "A broken profile must notify the reader and mention fallback: count="
            .. tostring(#notices) .. " first=" .. tostring(notices[1])
            .. " notify=" .. tostring(plugin.notify) .. " err=" .. tostring(plugin.hint_profile_error))
    local fallback_record = overlay_state.automatic.lookup("ubiquitous")
    assert(fallback_record and fallback_record.score == nil,
        "A broken profile must fall back to standard rules")

    -- Missing profile file is also an explicit fallback, not a crash.
    plugin.hint_profile_paths.custom = "/tmp/lexiread-no-profile.json"
    plugin:refreshOverlay()
    assert(plugin.hint_profile_error == "profile file is missing")
    assert(overlay_state.automatic.lookup("ubiquitous").score == nil)

    -- Off returns to exact old behavior and clears the profile error.
    plugin.hint_profile_paths.custom = accept_path
    selectionItem.sub_item_table[1].callback()
    assert(settings.auto_hint_selection == 1)
    assert(selectionItem.text_func():find("Off", 1, true))
    assert(overlay_state.automatic.lookup("ubiquitous").score == nil)
    plugin.hint_profile_paths = nil
    plugin.notify = nil
    settings.auto_hint_selection = nil
    os.remove(accept_path)
    os.remove(reject_path)
    os.remove(broken_path)
end

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("Main behavior tests passed")
