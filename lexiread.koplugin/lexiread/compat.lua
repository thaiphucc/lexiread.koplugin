local Compat = {}

local function pluginLoader()
    local ok, loader = pcall(require, "pluginloader")
    return ok and type(loader) == "table" and loader or nil
end

local function loadedPlugin(loader, name)
    if not loader then return nil end
    if type(loader.loaded_plugins) == "table" then
        local plugin = loader.loaded_plugins[name]
        if type(plugin) == "table" then return plugin end
    end
    if type(loader.getPluginInstance) == "function" then
        local ok, plugin = pcall(loader.getPluginInstance, loader, name)
        if ok and type(plugin) == "table" then return plugin end
    end
end

local function enabledPlugin(loader, name)
    if not (loader and type(loader.enabled_plugins) == "table") then return false end
    for _, plugin in ipairs(loader.enabled_plugins) do
        if type(plugin) == "table" and plugin.name == name then return true end
    end
    return false
end

-- Host detection is intentionally cheap and safe to repeat. KOReader creates
-- UI plugin instances in path order, so LexiRead can initialize before either
-- host. The enabled list therefore matters as much as ui.<name>.
function Compat.detect(ui)
    ui = type(ui) == "table" and ui or {}
    if ui.zenos == true or type(ui.zenos) == "table" then return "zenos", ui.zenos end
    if ui.zen_ui == true or type(ui.zen_ui) == "table" then return "zenos", ui.zen_ui end
    if ui.simpleui == true or type(ui.simpleui) == "table" then return "simpleui", ui.simpleui end

    local loader = pluginLoader()
    local zen = loadedPlugin(loader, "zenos") or loadedPlugin(loader, "zen_ui")
    if zen then return "zenos", zen end
    local simple = loadedPlugin(loader, "simpleui")
    if simple then return "simpleui", simple end
    if enabledPlugin(loader, "zenos") or enabledPlugin(loader, "zen_ui") then
        return "zenos"
    end
    if enabledPlugin(loader, "simpleui") then return "simpleui" end
    return "stock"
end

local function isZen(ui)
    return Compat.detect(ui) == "zenos"
end

-- SimpleUI quick action -----------------------------------------------------

local simple_action = {
    owners = setmetatable({}, { __mode = "k" }),
    order = {},
    qa = nil,
    registered = false,
}

local function removeOwner(order, owner)
    for index = #order, 1, -1 do
        if order[index] == owner then table.remove(order, index) end
    end
end

local function currentSimpleOwner()
    for index = #simple_action.order, 1, -1 do
        local owner = simple_action.order[index]
        if simple_action.owners[owner] then return owner end
    end
end

local function unregisterSimpleAction()
    if simple_action.registered and simple_action.qa
        and type(simple_action.qa.unregister) == "function" then
        pcall(simple_action.qa.unregister, "lexiread_open")
    end
    simple_action.registered = false
    simple_action.qa = nil
end

function Compat.installSimpleUI(ui, label, callback)
    if Compat.detect(ui) ~= "simpleui" then return false end
    local ok, qa = pcall(require, "features/sui_quickactions")
    if not ok or type(qa) ~= "table" or type(qa.register) ~= "function" then
        return false
    end
    simple_action.owners[ui] = callback
    removeOwner(simple_action.order, ui)
    simple_action.order[#simple_action.order + 1] = ui
    if simple_action.registered and simple_action.qa == qa then return true end

    local registered = pcall(qa.register, {
        id = "lexiread_open",
        label = label or "LexiRead",
        -- SimpleUI renders an unknown icon as the first letter of the label.
        -- Avoid shipping a second icon asset just for an optional host.
        icon = "",
        is_in_place = true,
        is_async_in_place = true,
        execute = function()
            local current = currentSimpleOwner()
            local action = current and simple_action.owners[current]
            if action then action() end
        end,
    })
    if not registered then
        simple_action.owners[ui] = nil
        removeOwner(simple_action.order, ui)
        return false
    end
    simple_action.qa = qa
    simple_action.registered = true
    return true
end

function Compat.releaseSimpleUI(ui)
    if not simple_action.owners[ui] then return end
    simple_action.owners[ui] = nil
    removeOwner(simple_action.order, ui)
    if not currentSimpleOwner() then unregisterSimpleAction() end
end

-- ZenOS dictionary buttons --------------------------------------------------

local dictionary = {
    classifier_owners = setmetatable({}, { __mode = "k" }),
    layout_owners = setmetatable({}, { __mode = "k" }),
    classifier = nil,
    original_classify = nil,
    original_should_show = nil,
    dql = nil,
    original_build = nil,
}

local function classifierIds()
    local ids = {}
    for owner in pairs(dictionary.classifier_owners) do
        for id in pairs(dictionary.classifier_owners[owner]) do ids[id] = true end
    end
    return ids
end

local function layoutIds()
    local ids = {}
    for owner in pairs(dictionary.layout_owners) do
        for id in pairs(dictionary.layout_owners[owner]) do ids[id] = true end
    end
    return ids
end

local function restoreClassifier()
    if not dictionary.classifier then return end
    if dictionary.original_classify then
        dictionary.classifier.settingForDictButton = dictionary.original_classify
    end
    if dictionary.original_should_show then
        dictionary.classifier.shouldShow = dictionary.original_should_show
    end
    dictionary.classifier = nil
    dictionary.original_classify = nil
    dictionary.original_should_show = nil
end

local function visible(button)
    if type(button) ~= "table" or not button.id then return false end
    if type(button.show_func) == "function" then
        local ok, show = pcall(button.show_func, button.popup or button)
        if not ok or not show then return false end
    end
    return true
end

local function restoreLayout()
    if dictionary.dql and dictionary.original_build then
        dictionary.dql.buildButtonLayout = dictionary.original_build
    end
    dictionary.dql = nil
    dictionary.original_build = nil
end

local function installLayoutFallback(owner, ids)
    local DictQuickLookup = package.loaded["ui/widget/dictquicklookup"]
    if type(DictQuickLookup) ~= "table"
        or type(DictQuickLookup.buildButtonLayout) ~= "function" then
        return
    end
    if dictionary.dql and dictionary.dql ~= DictQuickLookup then restoreLayout() end
    dictionary.layout_owners[owner] = ids
    if dictionary.dql == DictQuickLookup then return end

    dictionary.dql = DictQuickLookup
    dictionary.original_build = DictQuickLookup.buildButtonLayout
    DictQuickLookup.buildButtonLayout = function(self, ...)
        local buttons = dictionary.original_build(self, ...)
        if type(buttons) ~= "table" then return buttons end
        local wanted = layoutIds()
        local present = {}
        for _, row in ipairs(buttons) do
            for _, button in ipairs(row) do
                if wanted[button.id] then present[button.id] = true end
            end
        end
        local extras = {}
        local specs = self.ui and self.ui.dictionary and self.ui.dictionary._dict_buttons
        for id in pairs(wanted) do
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
                        hold_callback = spec.hold_callback and function()
                            return spec.hold_callback(self)
                        end,
                    }
                end
            end
        end
        if #extras > 0 then buttons[#buttons + 1] = extras end
        return buttons
    end
end

function Compat.keepZenDictionaryButtons(ui, ...)
    if not isZen(ui) then return end
    local wanted = {}
    for index = 1, select("#", ...) do
        local id = select(index, ...)
        if type(id) == "string" then wanted[id] = true end
    end
    local ok, items = pcall(require, "modules/reader/lookup_plugin_items")
    if ok and type(items) == "table"
        and type(items.settingForDictButton) == "function" then
        dictionary.classifier_owners[ui] = wanted
        if dictionary.classifier == items then return end
        restoreClassifier()
        dictionary.classifier = items
        dictionary.original_classify = items.settingForDictButton
        items.settingForDictButton = function(button)
            local ids = classifierIds()
            if type(button) == "table" and ids[button.id] then return "show_lexiread" end
            return dictionary.original_classify(button)
        end
        if type(items.shouldShow) == "function" then
            dictionary.original_should_show = items.shouldShow
            items.shouldShow = function(config, setting, section)
                -- Only LexiRead's dedicated setting is forced. Unknown
                -- third-party buttons keep ZenOS' own policy.
                if setting == "show_lexiread" then return true end
                return dictionary.original_should_show(config, setting, section)
            end
        end
        return
    end

    -- Older or partially loaded ZenOS builds may not expose the classifier.
    -- Keep this narrower fallback isolated and reversible.
    installLayoutFallback(ui, wanted)
end

-- ZenOS inline tap guard ----------------------------------------------------

local inline_taps = setmetatable({}, { __mode = "k" })

function Compat.inlineOverrides(ui, base)
    local overrides, seen = {}, {}
    for _, id in ipairs(base or {}) do
        if not seen[id] then
            seen[id] = true
            overrides[#overrides + 1] = id
        end
    end
    if not isZen(ui) then return overrides end
    local ids = {}
    for id, zone in pairs(ui._zones or {}) do
        local ges = zone and zone.def and zone.def.ges
        if type(id) == "string" and id ~= "lexiread_lookup"
            and (ges == "tap" or ges == "hold") and not seen[id] then
            ids[#ids + 1] = id
        end
    end
    table.sort(ids)
    for _, id in ipairs(ids) do
        seen[id] = true
        overrides[#overrides + 1] = id
    end
    return overrides
end

function Compat.forwardInlineTaps(ui, hit_test, handler)
    if not isZen(ui) or type(ui.handleEvent) ~= "function" or inline_taps[ui] then return end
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

function Compat.release(ui)
    Compat.releaseSimpleUI(ui)
    Compat.releaseInlineTaps(ui)
    if dictionary.classifier_owners[ui] then
        dictionary.classifier_owners[ui] = nil
        if not next(dictionary.classifier_owners) then restoreClassifier() end
    end
    if dictionary.layout_owners[ui] then
        dictionary.layout_owners[ui] = nil
        if not next(dictionary.layout_owners) then restoreLayout() end
    end
end

return Compat