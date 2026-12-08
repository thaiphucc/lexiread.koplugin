local Compat = {}
local installed_for = setmetatable({}, { __mode = "k" })
local inline_taps = setmetatable({}, { __mode = "k" })

function Compat.keepZenDictionaryButtons(ui, details_id, known_id)
    if not ui.zenos then return end
    -- ZenOS v4.4.1 classifies dictionary buttons before laying out its
    -- replacement popup. Classify LexiRead's own buttons as a companion.
    local items = package.loaded["modules/reader/lookup_plugin_items"]
    if type(items) ~= "table" or type(items.settingForDictButton) ~= "function" or installed_for[items] then return end
    local classify = items.settingForDictButton
    items.settingForDictButton = function(button)
        if type(button) == "table" and (button.id == details_id or button.id == known_id) then
            return "show_lexiread"
        end
        return classify(button)
    end
    installed_for[items] = true
end

function Compat.forwardInlineTaps(ui, hit_test, handler)
    -- ZenOS v4.4.1 swallows every tap for 600 ms after a hold release. A
    -- LexiRead hint is painted below that guard, so tapping it inside the
    -- window would otherwise do nothing. Wrap the current ReaderUI handler
    -- and only consume taps that hit a rendered hint or marked word.
    if not ui.zenos or type(ui.handleEvent) ~= "function" or inline_taps[ui] then return end
    local original = ui.handleEvent
    local wrapper = function(self, event)
        if event and event.handler == "onGesture" then
            local gesture = event.args and event.args[1]
            if type(gesture) == "table" and gesture.ges == "tap" and gesture.pos then
                local hit = hit_test(gesture.pos.x, gesture.pos.y)
                if hit then
                    local handled = handler(gesture, hit)
                    if handled ~= nil and handled ~= false then return true end
                end
            end
        end
        return original(self, event)
    end
    inline_taps[ui] = { original = original, wrapper = wrapper }
    ui.handleEvent = wrapper
end

function Compat.releaseInlineTaps(ui)
    local entry = inline_taps[ui]
    if entry and ui.handleEvent == entry.wrapper then
        ui.handleEvent = entry.original
    end
    inline_taps[ui] = nil
end

return Compat
