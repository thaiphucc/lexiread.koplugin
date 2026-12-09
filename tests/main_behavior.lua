local saved = {}
local modules = {
    "ffi/blitbuffer", "datastorage", "ui/widget/infomessage", "device", "ffi/util",
    "ui/trapper", "ui/uimanager", "ui/widget/container/widgetcontainer",
    "libs/libkoreader-lfs", "logger", "gettext", "lexiread/compat",
    "lexiread/definitions", "lexiread/history", "lexiread/hints", "lexiread/hub",
    "lexiread/library", "lexiread/lookup", "lexiread/navigation", "lexiread/overlay",
    "lexiread/schedule", "lexiread/store", "lexiread/words",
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
local hints = { SOURCE = "lexiread-hints" }
function hints.lookup(key)
    calls.lookup = (calls.lookup or 0) + 1
    return key == "argument" and bundled_hint or nil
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
package.loaded["ffi/util"] = { template = function() return function(value) return value end end }
package.loaded["ui/trapper"] = { wrap = function(_, fn) return fn() end }
package.loaded["ui/uimanager"] = {
    show = function() end,
    close = function() end,
    getTopmostVisibleWidget = function() return nil end,
}
package.loaded["ui/widget/container/widgetcontainer"] = { extend = function(_, child) return class():extend(child) end }
package.loaded["libs/libkoreader-lfs"] = {}
package.loaded["logger"] = { warn = function() end }
package.loaded["gettext"] = setmetatable({ ngettext = function(one) return one end }, {
    __call = function(_, text) return text end,
})
package.loaded["lexiread/compat"] = {}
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
            configure = function(_, enabled, style, eligible, hint_position)
                overlay_state.enabled = enabled
                overlay_state.style = style
                overlay_state.eligible = eligible
                overlay_state.hint_position = hint_position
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
end
function store:setSetting(key, value)
    calls.setting = { key = key, value = value }
    if key == "hint_dictionary" then hint_setting = value end
end
function store:wordHint(key, source)
    if source == "lexiread-hints" then return bundled_hint end
    return dictionary_hint
end
function store:getWord(key)
    return { key = key, status = "tracked", lookup_count = 3 }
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
plugin.threshold = 3
plugin:refreshOverlay()
assert(overlay_state.eligible.argument == bundled_hint,
    "The bundled hint must be used when selected")
assert(plugin:hintFor("argument") == bundled_hint)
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

local items = {}
plugin.menuState = function() return { due = 0, waiting = 0, words = 0, has_document = false } end
plugin:addToMainMenu(items)
assert(items.lexiread and items.lexiread.sub_item_table_func, "The native LexiRead entry must open a submenu")
local sections = items.lexiread.sub_item_table_func()
assert(sections[1].id == "review" and sections[3].id == "book")
assert(sections[4].sub_item_table_func and sections[5].sub_item_table_func and sections[6].sub_item_table_func,
    "Submenus must be created lazily when opened")
assert(hub.shown == 0, "The native menu must not open a floating dialog")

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

for name, module in pairs(saved) do package.loaded[name] = module end
print("Main behavior tests passed")
