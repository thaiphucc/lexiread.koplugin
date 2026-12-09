local function freshCompat()
    package.loaded["lexiread/compat"] = nil
    return require("lexiread/compat")
end

local saved_loader = package.loaded["pluginloader"]
local saved_qa = package.loaded["features/sui_quickactions"]
local saved_items = package.loaded["modules/reader/lookup_plugin_items"]
local saved_dql = package.loaded["ui/widget/dictquicklookup"]

-- Host detection must work before the host plugin instance exists: KOReader
-- creates plugins in path order, so LexiRead can initialize before SimpleUI.
package.loaded["pluginloader"] = {}
local Compat = freshCompat()
assert(Compat.detect({}) == "stock", "No host must use stock behavior")
local zen = { name = "zenos" }
local host, instance = Compat.detect({ zenos = zen })
assert(host == "zenos" and instance == zen)
local legacy_zen = { name = "zen_ui" }
host, instance = Compat.detect({ zen_ui = legacy_zen })
assert(host == "zenos" and instance == legacy_zen, "Legacy ZenUI installs must be detected")
local simple = { name = "simpleui" }
host, instance = Compat.detect({ simpleui = simple })
assert(host == "simpleui" and instance == simple)

package.loaded["pluginloader"] = { loaded_plugins = { zen_ui = legacy_zen } }
host, instance = Compat.detect({})
assert(host == "zenos" and instance == legacy_zen, "PluginLoader must resolve legacy ZenOS")
package.loaded["pluginloader"] = { enabled_plugins = { { name = "simpleui" } } }
assert(Compat.detect({}) == "simpleui", "Enabled SimpleUI must be visible before instantiation")
package.loaded["pluginloader"] = { enabled_plugins = { { name = "zenos" } } }
assert(Compat.detect({}) == "zenos", "Enabled ZenOS must be visible before instantiation")

-- SimpleUI's documented external Quick Action API is the integration seam.
local registrations, unregistrations = {}, {}
local QA = {
    register = function(descriptor) registrations[#registrations + 1] = descriptor end,
    unregister = function(id) unregistrations[#unregistrations + 1] = id end,
}
package.loaded["features/sui_quickactions"] = QA
package.loaded["pluginloader"] = { enabled_plugins = { { name = "simpleui" } } }
Compat = freshCompat()
local calls = 0
local ui_a = {}
assert(Compat.installSimpleUI(ui_a, "LexiRead", function() calls = calls + 1 end))
assert(#registrations == 1, "SimpleUI action must register once")
local descriptor = registrations[1]
assert(descriptor.id == "lexiread_open" and descriptor.label == "LexiRead")
assert(descriptor.is_in_place == true and descriptor.is_async_in_place == true,
    "Opening a persistent LexiRead surface must be an async in-place action")
descriptor.execute({})
assert(calls == 1, "The registered action must open LexiRead")
assert(Compat.installSimpleUI(ui_a, "LexiRead", function() calls = calls + 10 end))
assert(#registrations == 1, "Repeated installation must not duplicate the action")

local ui_b = {}
assert(Compat.installSimpleUI(ui_b, "LexiRead", function() calls = calls + 100 end))
assert(#registrations == 1, "A second live UI must reuse the action descriptor")
descriptor.execute({})
assert(calls == 101, "The newest live UI must own the action")
Compat.releaseSimpleUI(ui_b)
assert(#unregistrations == 0, "Closing one UI must not remove another UI's action")
descriptor.execute({})
assert(calls == 111, "The remaining UI must resume ownership")
Compat.releaseSimpleUI(ui_a)
assert(#unregistrations == 1 and unregistrations[1] == "lexiread_open",
    "The last owner must unregister the action")

package.loaded["features/sui_quickactions"] = nil
Compat = freshCompat()
assert(not Compat.installSimpleUI({}, "LexiRead", function() end),
    "A missing SimpleUI module must leave stock behavior intact")

-- ZenOS classifier: dedicated LexiRead visibility only. Never enable unknown
-- third-party buttons and never mutate the host configuration.
local classify_calls, should_show_calls = 0, 0
local items = {
    settingForDictButton = function(button)
        classify_calls = classify_calls + 1
        return "original_" .. tostring(button.id)
    end,
    shouldShow = function(config, setting, section)
        should_show_calls = should_show_calls + 1
        return setting == "original_setting"
    end,
}
local dql = { buildButtonLayout = function() return {} end }
local original_build = dql.buildButtonLayout
package.loaded["modules/reader/lookup_plugin_items"] = items
package.loaded["ui/widget/dictquicklookup"] = dql
Compat = freshCompat()
local zen_a = { zenos = {} }
Compat.keepZenDictionaryButtons(zen_a, "lexiread_lookups")
local wrapped_classify = items.settingForDictButton
local wrapped_should_show = items.shouldShow
assert(items.settingForDictButton({ id = "lexiread_lookups" }) == "show_lexiread")
assert(items.settingForDictButton({ id = "other" }) == "original_other")
assert(items.shouldShow({}, "show_lexiread", "dict_quick_lookup") == true)
assert(items.shouldShow({}, "other", "dict_quick_lookup") == false,
    "Other plugins must keep the host's visibility policy")
assert(dql.buildButtonLayout == original_build,
    "The classifier seam must replace the fragile layout re-wrap")
Compat.keepZenDictionaryButtons(zen_a, "lexiread_lookups")
assert(items.settingForDictButton == wrapped_classify, "Repeated install must not stack")

local zen_b = { zen_ui = {} }
Compat.keepZenDictionaryButtons(zen_b, "lexiread_lookups")
Compat.release(zen_a)
assert(items.settingForDictButton == wrapped_classify, "A second owner must keep the patch alive")
Compat.release(zen_b)
assert(items.settingForDictButton ~= wrapped_classify)
assert(items.shouldShow ~= wrapped_should_show)
assert(items.settingForDictButton({ id = "lexiread_lookups" }) == "original_lexiread_lookups")
assert(items.shouldShow({}, "show_lexiread", "dict_quick_lookup") == false)

-- ZenOS uses dynamic overrides so host zones cannot swallow hint taps.
Compat = freshCompat()
local base = { "tap_forward", "readermenu_tap" }
local plain = Compat.inlineOverrides({}, base)
assert(#plain == 2 and plain[1] == "tap_forward" and plain[2] == "readermenu_tap")
assert(base[1] == "tap_forward" and #base == 2, "Base overrides must not be mutated")
local zen_ui = {
    zenos = {},
    _zones = {
        tap_forward = { def = { ges = "tap" } },
        zen_pin_tap = { def = { ges = "tap" } },
        zen_pin_hold = { def = { ges = "hold" } },
        zen_swipe = { def = { ges = "swipe" } },
        lexiread_lookup = { def = { ges = "tap" } },
    },
}
local overrides = Compat.inlineOverrides(zen_ui, base)
local seen = {}
for _, id in ipairs(overrides) do seen[id] = (seen[id] or 0) + 1 end
assert(seen.tap_forward == 1 and seen.readermenu_tap == 1)
assert(seen.zen_pin_tap == 1 and seen.zen_pin_hold == 1, "ZenOS tap/hold zones must be covered")
assert(not seen.zen_swipe, "Unrelated gestures must keep their behavior")
assert(not seen.lexiread_lookup, "LexiRead must not override its own zone")

package.loaded["pluginloader"] = saved_loader
package.loaded["features/sui_quickactions"] = saved_qa
package.loaded["modules/reader/lookup_plugin_items"] = saved_items
package.loaded["ui/widget/dictquicklookup"] = saved_dql
package.loaded["lexiread/compat"] = nil

print("Host integration tests passed")