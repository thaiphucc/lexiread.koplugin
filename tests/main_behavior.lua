local saved = {}
local modules = {
    "ffi/blitbuffer", "datastorage", "ui/widget/infomessage", "device", "ffi/util",
    "ui/trapper", "ui/uimanager", "ui/widget/container/widgetcontainer",
    "libs/libkoreader-lfs", "logger", "gettext", "lexiread/compat",
    "lexiread/definitions", "lexiread/history", "lexiread/hints", "lexiread/hub",
    "lexiread/library", "lexiread/lookup", "lexiread/navigation", "lexiread/overlay",
    "lexiread/schedule", "lexiread/store", "lexiread/words", "lexiread/hint_quality",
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
    setDirty = function() end,
}
package.loaded["ui/widget/container/widgetcontainer"] = { extend = function(_, child) return class():extend(child) end }
package.loaded["libs/libkoreader-lfs"] = {}
package.loaded["logger"] = { warn = function() end }
package.loaded["gettext"] = setmetatable({ ngettext = function(one) return one end }, {
    __call = function(_, text) return text end,
})
local current_host = "stock"
package.loaded["lexiread/compat"] = {
    detect = function() return current_host end,
    installSimpleUI = function() return false end,
    keepZenDictionaryButtons = function() end,
    inlineOverrides = function(_, base) return base end,
    forwardInlineTaps = function() end,
    release = function() end,
}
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
package.loaded["lexiread/words"] = { key = function(text) return (text or ""):lower() end, clean = function(text) return text end }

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
function store:getWord(key)
    return { key = key, status = word_status, lookup_count = 3 }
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
assert(overlay_state.automatic and overlay_state.automatic.lookup("analysis"),
    "A metadata candidate must be available without lookup history")
assert(plugin:hintFor("argument") == bundled_hint)
hint_setting = "en-en"
dictionary_hint = nil
settings.auto_hint_density = 3
plugin.auto_hints = nil
assert(plugin:buildAutoHints(), "Automatic hints must build with another definition source")
local fallback = assert(plugin:autoHintFor("analysis"),
    "An untracked word must fall back to the bundled concise glossary")
assert(fallback ~= "", "An eligible word must have a concise hint")
assert(plugin:autoHintFor("conundrum") == nil,
    "A matching glossary definition without Longman difficulty labels is manual-only")
settings.auto_hint_density = nil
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

local items = {}
plugin.menuState = function() return { due = 0, waiting = 0, words = 0, has_document = false } end
plugin:addToMainMenu(items)
assert(items.lexiread and items.lexiread.sub_item_table_func, "The native LexiRead entry must open a submenu")
local sections = items.lexiread.sub_item_table_func()
assert(sections[1].id == "review" and sections[3].id == "book")
assert(sections[4].sub_item_table_func and sections[5].sub_item_table_func and sections[6].sub_item_table_func,
    "Submenus must be created lazily when opened")
assert(hub.shown == 0, "The native menu must not open a floating dialog")
local wordwise = sections[4].sub_item_table_func()
local auto
for _, row in ipairs(wordwise) do if row.id == "auto" then auto = row end end
assert(auto, "Automatic hints group missing from Word Wise")
assert(auto.text_func():find("Balanced", 1, true), auto.text_func())
local function autoItem(id)
    for _, item in ipairs(auto.sub_item_table) do
        if item.id == id then return item end
    end
end
local autoShow = assert(autoItem("auto_show"), "Show automatic hints missing")
assert(autoShow.checked_func() == true)
assert(autoItem("auto_hint_density").text_func():find("Word difficulty", 1, true))
assert(autoItem("auto_technical").checked_func() == false)
assert(autoItem("auto_subject").checked_func() == false)
assert(autoItem("auto_awl").checked_func() == true)
autoItem("auto_technical").callback()
assert(autoItem("auto_technical").checked_func() == true)
autoShow.callback()
assert(autoShow.checked_func() == false)
assert(auto.text_func():find("Off", 1, true), auto.text_func())

-- Known/hidden suppression must invalidate an automatic hint even when the
-- manual marker did not change.
plugin.overlay = package.loaded["lexiread/overlay"].new()
plugin.overlay.enabled = true
plugin.overlay.eligible = {}
plugin.overlay.auto_disabled = {}
local resets = 0
plugin.overlay.resetLayout = function() resets = resets + 1 end
plugin.threshold = 3
plugin:updateMark("argument", false)
word_status = "known"
plugin:updateMark("argument", false)
assert(plugin.overlay.auto_disabled.argument == true, "Known word must suppress automatic hints")
assert(resets >= 2, "Changing automatic suppression must invalidate the painted page")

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
    local stale_target = { id = "lexiread", text = "LexiRead" }
    local menu = {
        menu_items = { lexiread = stale_target },
        tab_item_table = { { stale_target } },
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
    current_host = "zenos"
    plugin.ui = { menu = menu }
    assert(plugin:showLexiReadMenu() == launcher)
    assert(menu_closed, "The stock menu must close before the ZenOS launcher opens")
    assert(hub.shown == 0, "ZenOS must not fall back to the stock floating menu")
    current_host = "stock"
    package.loaded["modules/menu/app_launcher/plugin_scan"] = saved_scanner
end

plugin.ui = nil
assert(plugin:showLexiReadMenu() == true)
assert(hub.shown == 1, "No native menu API must retain the Hub fallback")

for name, module in pairs(saved) do package.loaded[name] = module end
print("Main behavior tests passed")
