local Compat = {}
local installed_for = setmetatable({}, { __mode = "k" })
local visibility_installed_for = setmetatable({}, { __mode = "k" })
local layout_installed_for = setmetatable({}, { __mode = "k" })
local inline_taps = setmetatable({}, { __mode = "k" })
local lookup_items
local lookup_items_loaded = false

local function lookupPluginItems()
    if not lookup_items_loaded then
        local ok, items = pcall(require, "modules/reader/lookup_plugin_items")
        if ok and type(items) == "table" then
            lookup_items = items
            lookup_items_loaded = true
        end
    end
    return lookup_items
end

local function isLexiRead(button, details_id, known_id)
    return type(button) == "table" and (button.id == details_id or button.id == known_id)
end

local function visible(button)
    if type(button) ~= "table" or not button.id then return false end
    if type(button.show_func) == "function" then
        local ok, show = pcall(button.show_func, button.popup or button)
        -- Match ReaderDictionary:populatePluginButtons, which treats only a
        -- truthy result as visible.
        if not ok or not show then return false end
    end
    return true
end

-- ZenOS flattens unknown buttons into its own rows. Its classifier is the
-- clean integration point, but older/late-loaded ZenOS builds may not expose
-- that module yet. Keep LexiRead actions reachable in both cases.
function Compat.keepZenDictionaryButtons(ui, details_id, known_id)
    if not ui or not ui.zenos then return end
    local items = lookupPluginItems()
    if type(items) == "table" then
        if type(items.settingForDictButton) == "function" and not installed_for[items] then
            local classify = items.settingForDictButton
            items.settingForDictButton = function(button)
                if isLexiRead(button, details_id, known_id) then return "show_lexiread" end
                return classify(button)
            end
            installed_for[items] = true
        end
        if type(items.shouldShow) == "function" and not visibility_installed_for[items] then
            local show = items.shouldShow
            items.shouldShow = function(config, setting, section)
                -- Do not enable ZenOS's global "other items" switch.
                if setting == "show_lexiread" then return true end
                return show(config, setting, section)
            end
            visibility_installed_for[items] = true
        end
    end

    local DictQuickLookup = package.loaded["ui/widget/dictquicklookup"]
    if type(DictQuickLookup) ~= "table" or type(DictQuickLookup.buildButtonLayout) ~= "function"
        or layout_installed_for[DictQuickLookup] then
        return
    end
    local build = DictQuickLookup.buildButtonLayout
    DictQuickLookup.buildButtonLayout = function(self, ...)
        local buttons = build(self, ...)
        if type(buttons) ~= "table" then return buttons end
        local ids = { [details_id] = true, [known_id] = true }
        local present = {}
        for row_index, row in ipairs(buttons) do
            for button_index, button in ipairs(row) do
                if ids[button.id] then present[button.id] = true end
            end
        end
        if present[details_id] and present[known_id] then return buttons end

        -- ZenOS's wrapper may have dropped one of our conditional buttons.
        -- Preserve the action it kept and append only the missing visible one.
        local extras = {}
        local specs = self.ui and self.ui.dictionary and self.ui.dictionary._dict_buttons
        for id_index, id in ipairs({ details_id, known_id }) do
            local spec = specs and specs[id]
            if spec and not present[id] then
                local candidate = { id = id, popup = self, show_func = spec.show_func }
                if visible(candidate) then
                    extras[#extras + 1] = {
                        id = id,
                        text = spec.text,
                        text_func = spec.text_func,
                        font_bold = spec.font_bold,
                        enabled = spec.enabled,
                        callback = spec.callback and function() return spec.callback(self) end,
                        hold_callback = spec.hold_callback and function() return spec.hold_callback(self) end,
                    }
                end
            end
        end
        if #extras == 0 then return buttons end
        buttons[#buttons + 1] = extras
        return buttons
    end
    layout_installed_for[DictQuickLookup] = true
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
