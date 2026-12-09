local Compat = require("lexiread/compat")

local function gesture(kind, x, y)
    return { handler = "onGesture", args = { { ges = kind, pos = { x = x, y = y } } } }
end

local originals = 0
local hits = 0
local seen_hit
local ui = {
    zenos = true,
    handleEvent = function(self, event)
        originals = originals + 1
        return "original"
    end,
}
local hit = { text = "conundrum" }
Compat.forwardInlineTaps(ui,
    function(x, y) return x == 10 and y == 20 and hit or nil end,
    function(gesture_arg, hit_arg)
        hits = hits + 1
        seen_hit = hit_arg
        assert(gesture_arg.ges == "tap")
        return true
    end)

assert(ui:handleEvent(gesture("tap", 10, 20)) == true, "a hint tap must be consumed")
assert(hits == 1 and originals == 0, "a hint tap must not reach the ZenOS guard")
assert(seen_hit == hit)

assert(ui:handleEvent(gesture("tap", 1, 2)) == "original", "a tap outside the hint must pass through")
assert(originals == 1 and hits == 1)
assert(ui:handleEvent(gesture("hold", 10, 20)) == "original", "only taps are forwarded")
assert(originals == 2 and hits == 1)

local fallback = {
    zenos = true,
    handleEvent = function() return "fallback" end,
}
local calls = 0
Compat.forwardInlineTaps(fallback,
    function() return hit end,
    function() calls = calls + 1; return false end)
assert(fallback:handleEvent(gesture("tap", 10, 20)) == "fallback", "an unhandled hit must fall through")
assert(calls == 1)

local plain = { handleEvent = function() return "plain" end }
local plain_handler = plain.handleEvent
Compat.forwardInlineTaps(plain, function() return hit end, function() return true end)
assert(plain.handleEvent == plain_handler, "non-ZenOS readers keep their own handler")

local once = {
    zenos = true,
    handleEvent = function() return "once" end,
}
local wrapper = once.handleEvent
Compat.forwardInlineTaps(once, function() return hit end, function() return true end)
local first = once.handleEvent
Compat.forwardInlineTaps(once, function() return nil end, function() return true end)
assert(once.handleEvent == first, "repeated registration must not stack wrappers")
Compat.releaseInlineTaps(once)
assert(once.handleEvent == wrapper, "release must restore the previous handler")

-- ZenOS must show LexiRead actions without enabling every unknown third-party
-- dictionary button. Simulate its lookup_plugin_items module.
local original_items = package.loaded["modules/reader/lookup_plugin_items"]
local items = {
    settingForDictButton = function(button) return nil end,
    shouldShow = function(config, setting, section)
        if setting then return config.highlight_lookup and config.highlight_lookup[setting] ~= false end
        return config[section] and config[section].allow_unknown_items == true
    end,
}
package.loaded["modules/reader/lookup_plugin_items"] = items
local zen = { zenos = true }
Compat.keepZenDictionaryButtons(zen, "lexiread_lookups", "lexiread_known")
local config = { highlight_lookup = {}, dict_quick_lookup = {} }
assert(items.settingForDictButton({ id = "lexiread_lookups" }) == "show_lexiread")
assert(items.shouldShow(config, "show_lexiread", "dict_quick_lookup"))
assert(not items.shouldShow(config, nil, "dict_quick_lookup"),
    "LexiRead must not enable unrelated third-party buttons")
config.highlight_lookup.show_other_companion = false
assert(not items.shouldShow(config, "show_other_companion", "dict_quick_lookup"),
    "Other companion settings must keep their original behavior")
package.loaded["modules/reader/lookup_plugin_items"] = original_items
package.loaded["modules/reader/lookup_plugin_items"] = nil
package.loaded["lexiread/compat"] = nil
local LateCompat = require("lexiread/compat")

-- Fallback for ZenOS versions/load orders that filter LexiRead before the
-- classifier patch is available. Only our buttons are re-added.
local saved_dql = package.loaded["ui/widget/dictquicklookup"]
local dql = {
    buildButtonLayout = function(self)
        return {
            { { id = "highlight", text = "Highlight" }, { id = "search", text = "Search" } },
            { { id = "other_plugin", text = "Other" } },
        }
    end,
}
package.loaded["ui/widget/dictquicklookup"] = dql
local visible_known = false
local spec_details = {
    id = "lexiread_lookups", text = "LexiRead",
    show_func = function() return true end,
    callback = function(popup) popup.called = "details" end,
}
local spec_known = {
    id = "lexiread_known", text = "I already know this word",
    show_func = function() return visible_known end,
    callback = function(popup) popup.called = "known" end,
}
local popup = {
    ui = { dictionary = { _dict_buttons = {
        lexiread_lookups = spec_details,
        lexiread_known = spec_known,
        other_plugin = { id = "other_plugin", text = "Other", show_func = function() return true end },
    } } },
}
LateCompat.keepZenDictionaryButtons({ zenos = true }, "lexiread_lookups", "lexiread_known")
local layout = dql.buildButtonLayout(popup)
local details
for row_index, row in ipairs(layout) do
    for button_index, button in ipairs(row) do
        assert(button.id ~= "other_plugin" or row[1].id == "other_plugin" or row[1].id == "highlight", "Existing ZenOS rows must stay intact")
        if button.id == "lexiread_lookups" then details = button end
        assert(button.id ~= "lexiread_known", "A hidden known button must stay hidden")
    end
end
assert(details, "LexiRead details must be restored when ZenOS drops it")
details.callback(popup)
assert(popup.called == "details", "Restored callback must target this popup")
visible_known = true
layout = dql.buildButtonLayout(popup)
local found_known, count = false, 0
for row_index, row in ipairs(layout) do
    for button_index, button in ipairs(row) do
        if button.id == "lexiread_known" then found_known = true end
        if button.id == "lexiread_lookups" or button.id == "lexiread_known" then count = count + 1 end
    end
end
assert(found_known and count == 2, "Both visible LexiRead actions must appear exactly once")
local duplicate = dql.buildButtonLayout(popup)
local dup_count = 0
for row_index, row in ipairs(duplicate) do
    for button_index, button in ipairs(row) do
        if button.id == "lexiread_lookups" or button.id == "lexiread_known" then dup_count = dup_count + 1 end
    end
end
assert(dup_count == 2, "Repeated layout builds must not duplicate actions")

local partial = {
    buildButtonLayout = function()
        return { { { id = "lexiread_lookups", text = "Existing" } } }
    end,
}
package.loaded["ui/widget/dictquicklookup"] = partial
local PartialCompat = require("lexiread/compat")
local partial_popup = {
    ui = { dictionary = { _dict_buttons = {
        lexiread_lookups = spec_details,
        lexiread_known = spec_known,
    } } },
}
PartialCompat.keepZenDictionaryButtons({ zenos = true }, "lexiread_lookups", "lexiread_known")
local partial_layout = partial.buildButtonLayout(partial_popup)
local kept_profile, kept_known = false, false
for row_index, row in ipairs(partial_layout) do
    for button_index, button in ipairs(row) do
        if button.id == "lexiread_lookups" and button.text == "Existing" then kept_profile = true end
        if button.id == "lexiread_known" then kept_known = true end
    end
end
assert(kept_profile and kept_known, "Partial ZenOS filtering must preserve both actions")
package.loaded["ui/widget/dictquicklookup"] = saved_dql

print("Compatibility tests passed")
