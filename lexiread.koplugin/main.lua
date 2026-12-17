local Blitbuffer = require("ffi/blitbuffer")
local DataStorage = require("datastorage")
local InfoMessage = require("ui/widget/infomessage")
local Device = require("device")
local Screen = Device.screen
local T = require("ffi/util").template
local Trapper = require("ui/trapper")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local _ = require("gettext")
local N_ = _.ngettext

local AutoHints = require("lexiread/auto_hints")
local Compat = require("lexiread/compat")
local Definitions = require("lexiread/definitions")
local History = require("lexiread/history")
local Hints = require("lexiread/hints")
local HintSelection = require("lexiread/hint_selection")
local Hub = require("lexiread/hub")
local Library = require("lexiread/library")
local Lookup = require("lexiread/lookup")
local WordLabels = require("lexiread/word_labels")
local Navigation = require("lexiread/navigation")
local Overlay = require("lexiread/overlay")
local Schedule = require("lexiread/schedule")
local Store = require("lexiread/store")
local Words = require("lexiread/words")

local LexiRead = WidgetContainer:extend{ name = "lexiread", is_doc_only = false }
local BUTTON_ID = "lexiread_lookups"
local KNOWN_BUTTON_ID = "lexiread_known"
local UNKNOWN_BUTTON_ID = "lexiread_unknown"
local DICTIONARY_BATCH = 16
local STYLES = { _("Underline"), _("Dotted underline"), _("Gray highlight") }
local STYLE_IDS = { "underline", "dotted", "gray" }
local HINT_POSITIONS = { "above", "below" }

local function sameLookupWord(a, b)
    return a ~= nil and b ~= nil
        and (a == b or tostring(a):lower() == tostring(b):lower())
end

local LOOKUP_CONTEXT_LIMIT = 8

local function rememberLookupContext(plugin, context, boxes, token)
    if not context then return end
    local pending = plugin.pending_lookup_contexts
    if not pending then
        pending = {}
        plugin.pending_lookup_contexts = pending
    end
    pending[#pending + 1] = {
        context = context, word_key = context.key, boxes = boxes, token = token,
    }
    while #pending > LOOKUP_CONTEXT_LIMIT do table.remove(pending, 1) end
end

local function forgetLookupContext(plugin, context)
    if not context then return end
    local pending = plugin.pending_lookup_contexts
    if pending then
        for index = #pending, 1, -1 do
            if pending[index].context == context then table.remove(pending, index) end
        end
    end
    if plugin.current_lookup_event == context then plugin.current_lookup_event = nil end
end

local function takeLookupContext(plugin, word, boxes, token)
    local word_key = Words.key(word)
    local pending = plugin.pending_lookup_contexts
    local context
    if pending then
        local token_index
        if token ~= nil then
            for index = 1, #pending do
                if pending[index].token == token then
                    token_index = index
                    break
                end
            end
        end
        if token_index then
            local entry = pending[token_index]
            if sameLookupWord(entry.word_key, word_key) then context = entry.context end
            table.remove(pending, token_index)
        else
            -- A preset retry may propagate a new close callback for the same
            -- unique occurrence. Accept only a unique box/word match; an
            -- ambiguous reused token must fall back.
            local matches = {}
            for index = 1, #pending do
                local entry = pending[index]
                if sameLookupWord(entry.word_key, word_key)
                    and ((boxes ~= nil and entry.boxes == boxes)
                        or (boxes == nil and entry.boxes == nil)) then
                    matches[#matches + 1] = index
                end
            end
            if #matches == 1 then
                context = pending[matches[1]].context
                table.remove(pending, matches[1])
            end
        end
    end
    if not context and token == nil and boxes == nil and #(pending or {}) == 0
        and plugin.current_lookup_event
        and sameLookupWord(plugin.current_lookup_event.key, word_key) then
        context = plugin.current_lookup_event
    end
    if plugin.current_lookup_event == context then plugin.current_lookup_event = nil end
    return context
end

function LexiRead:notify(message, timeout)
    UIManager:show(InfoMessage:new{ text = message, timeout = timeout })
end

function LexiRead:run(action, interactive)
    local ok, result, detail = pcall(action)
    if ok then return result, detail end
    logger.warn("LexiRead:", result)
    if interactive then
        self:notify(_("LexiRead could not complete this action. See the KOReader log for details."))
    end
end

function LexiRead:database()
    if not self.store then
        self.store = Store.open(require("lua-ljsqlite3/init"),
            self.settings_dir .. "/lexiread.sqlite3", os.time())
    end
    return self.store
end

function LexiRead:init()
    self.settings_dir = DataStorage:getSettingsDir()
    self.plugin_root = require("lexiread/update/install").root_from_source(debug.getinfo(1, "S").source)
    if not self.version then
        local meta
        if self.plugin_root then
            local ok, loaded = pcall(dofile, self.plugin_root .. "/_meta.lua")
            if ok and type(loaded) == "table" then meta = loaded end
        end
        self.version = meta and meta.version or nil
    end
    self.ui.menu:registerToMainMenu(self)
    if self.document and self.ui.dictionary then
        self:attachDictionary(self.ui.dictionary)
    end
end

function LexiRead:attachDictionary(dictionary)
    self.dictionary = dictionary
    self.original_lookup = dictionary.onLookupWord
    local original = self.original_lookup
    self.lookup_wrapper = function(dict, word, is_sane, boxes, highlight, link, close_callback)
        local pending = self.current_lookup_event
        local inline_context
        if pending then
            -- onInlineTap() arms one inline context immediately before calling
            -- onLookupWord(). For a selection lookup, preserve any previous
            -- async context in pending_lookup_contexts and start a fresh one.
            if pending.inline and pending.fresh then
                pending.fresh = nil
                inline_context = pending
            end
            self.current_lookup_event = nil
        end
        self:captureLookup(dict, word, is_sane, highlight, close_callback)
        local context = self.current_lookup_event or inline_context
        local wrapped_close = close_callback
        if context then
            self.current_lookup_event = context
            wrapped_close = function(...)
                forgetLookupContext(self, context)
                if close_callback then return close_callback(...) end
            end
            rememberLookupContext(self, context, boxes, wrapped_close)
        end
        local ok, result = pcall(original, dict, word, is_sane, boxes, highlight, link, wrapped_close)
        if not ok then
            forgetLookupContext(self, context)
            error(result, 0)
        end
        -- KOReader's dictionary lookup yields through Trapper before it calls
        -- showDict(), so contexts must survive this return. showDict() consumes
        -- the matching result token; a later lookup drops stale contexts.
        return result
    end
    dictionary.onLookupWord = self.lookup_wrapper
    if not dictionary.addToDictButtons then return end
    self.original_show_dict = dictionary.showDict
    local show_dict = self.original_show_dict
    if show_dict then
        self.show_wrapper = function(dict, word, results, boxes, link, close_callback)
            Compat.keepZenDictionaryButtons(self.ui, BUTTON_ID, KNOWN_BUTTON_ID, UNKNOWN_BUTTON_ID)
            local is_case_alias, case_hint = Words.caseHint(word)
            if is_case_alias and case_hint then
                -- StarDict can resolve May to Mayday or Lemay. Keep all native
                -- entries, but show the exact-case bundled meaning first.
                local amended = { { dict = Hints.SOURCE, word = word, definition = case_hint } }
                for _, result in ipairs(results or {}) do amended[#amended + 1] = result end
                results = amended
            end
            local lookup_context = takeLookupContext(self, word, boxes, close_callback)
            self:cacheDefinition(word, results, lookup_context)
            local lookup_word = { word = word }
            self.count_button.text_func = function()
                local row = self:getPopupWord(lookup_word)
                local count = row and row.lookup_count or 0
                return T(N_("Word profile · %1 lookup", "Word profile · %1 lookups", count), count)
            end
            return show_dict(dict, word, results, boxes, link, close_callback)
        end
        dictionary.showDict = self.show_wrapper
    end
    self.count_button = {
        id = BUTTON_ID,
        text = _("LexiRead"),
        font_bold = true,
        conditional = true,
        show_func = function(popup)
            local row = self:getPopupWord(popup)
            return row ~= nil
        end,
        callback = function(popup)
            self:run(function()
                local row = self:getPopupWord(popup)
                if not row then return end
                -- The profile is a separate sheet; do not leave the native
                -- dictionary visible but inert behind it.
                popup:onClose()
                Library.showProfile(self, row.key)
            end, true)
        end,
    }
    dictionary:addToDictButtons(self.count_button)
    dictionary:addToDictButtons{
        id = KNOWN_BUTTON_ID,
        text = _("I already know this word"),
        font_bold = false,
        conditional = true,
        show_func = function(popup)
            local row = self:getPopupWord(popup)
            return row and row.status == "tracked"
        end,
        callback = function(popup)
            self:run(function()
                local row = self:getPopupWord(popup)
                if not row then return end
                local key = row.key
                local resumes = self:setting("reopen_known", 1) ~= 0
                self:database():setStatus(key, "known")
                self.popup_key = nil
                self:updateMark(key, true)
                popup:onClose()
                self:notify(resumes
                    and _("Help is off for this word. Look it up again to turn it back on.")
                    or _("Help is off for this word. Turn it back on in My words."), 3)
            end, true)
        end,
    }
    dictionary:addToDictButtons{
        id = UNKNOWN_BUTTON_ID,
        text = _("I don't know this word"),
        conditional = true,
        show_func = function(popup)
            if popup.is_wiki or Words.key(popup.word or popup.lookupword) == "" then return false end
            local row = self:getPopupWord(popup)
            return not row or row.hint_requested ~= 1
        end,
        callback = function(popup)
            self:run(function()
                if self:requestWordHint(popup.word or popup.lookupword) then
                    popup:onClose()
                    self:notify(_("Hint saved for this word."), 3)
                end
            end, true)
        end,
    }
end

function LexiRead:getPopupWord(popup)
    if popup.is_wiki then return end
    -- word is the reader selection; lookupword follows the displayed StarDict entry.
    local key = Words.key(popup.word or popup.lookupword)
    if key == "" then return end
    if self.popup_key ~= key then
        self.popup_key = key
        self.popup_word = self:run(function() return self:database():getWord(key) end)
    end
    return self.popup_word
end

function LexiRead:captureLookup(dictionary, word, is_sane, highlight, close_callback)
    if not highlight or highlight ~= self.ui.highlight or close_callback then return end
    self:run(function()
        self:trackLookup(Lookup.fromSelection(self.ui, dictionary, os.time(), word, is_sane, highlight, close_callback))
    end)
end

function LexiRead:trackLookup(event, inline)
    local event_id = event and self:database():recordReadingLookup(event)
    if event_id then
        self.popup_key = nil
        local key = Words.key(event.word)
        self.current_lookup_event = {
            id = event_id, key = key, excerpt = event.excerpt or "", inline = inline and true or false,
            fresh = inline and true or false,
        }
        self:createCards(key)
        self:updateMark(key, true)
    end
end

function LexiRead:cacheDefinition(word, results, lookup_context)
    if not results or not results[1] then return end
    self:run(function()
        local key = Words.key(word)
        if key == "" then return end
        local store = self:database()
        if not store:getWord(key) then return end
        local saved = false
        local contextual_enabled = Navigation.contextual_sense_enabled(
            self:setting("contextual_sense", 1))
        for _, source in ipairs(self:definitionSources(true)) do
            local definition, hint, entry = Definitions.find(results, source, word)
            if definition then
                store:saveDefinition(key, source, definition, hint, entry)
                saved = true
            end
            if contextual_enabled and lookup_context and lookup_context.id
                and sameLookupWord(lookup_context.key, key)
                and type(lookup_context.excerpt) == "string" and lookup_context.excerpt ~= "" then
                local ok, sense = pcall(Definitions.selectSense, results, source, word,
                    lookup_context.excerpt)
                if not ok then
                    logger.warn("LexiRead WSD:", sense)
                elseif sense and type(sense.text) == "string" and sense.text ~= "" then
                    store:saveLookupSense(lookup_context.id, source, sense.text)
                end
            end
        end
        if saved then
            self:updateMark(key, true)
            self:createCards(key)
        end
    end)
end

function LexiRead:hintDictionaryLabel()
    local source = self:hintDictionary()
    if not source then return _("Choose") end
    if source == Hints.SOURCE then return _("LexiRead glossary (built in)") end
    return source
end

function LexiRead:hintDictionary()
    local source = self:database():getSetting("hint_dictionary")
    if source == nil then
        -- First run: the bundled glossary is the default source. An explicit
        -- empty string still means the user turned hints off.
        source = Hints.SOURCE
        self:database():setSetting("hint_dictionary", source)
    end
    if source == "" or source == Hints.SOURCE then return source ~= "" and source or nil end
    if not self.dictionary then return source end
    for name_index, name in ipairs(self.dictionary.enabled_dict_names or {}) do
        if name == source then return source end
    end
end

function LexiRead:defaultReviewDictionary()
    local dictionary = self.dictionary or self.ui and self.ui.dictionary
    return dictionary and dictionary.enabled_dict_names and dictionary.enabled_dict_names[1]
end

function LexiRead:reviewDictionary()
    local override = self:setting("review_dictionary", "")
    if override ~= "" then
        local dictionary = self.dictionary or self.ui and self.ui.dictionary
        for _, name in ipairs(dictionary and dictionary.enabled_dict_names or {}) do
            if name == override then return override end
        end
    end
    local source = self:hintDictionary()
    if source and source ~= Hints.SOURCE then return source end
    return self:defaultReviewDictionary()
end

function LexiRead:definitionSources(include_default)
    local sources, seen = {}, {}
    local function add(source)
        if source and source ~= Hints.SOURCE and not seen[source] then
            sources[#sources + 1] = source
            seen[source] = true
        end
    end
    add(self:reviewDictionary())
    add(self:hintDictionary())
    if include_default then add(self:defaultReviewDictionary()) end
    return sources
end

function LexiRead:hintFor(key)
    local source = self:hintDictionary()
    if not source then return end
    if source == Hints.SOURCE then
        local hint = Hints.lookup(key)
        if hint then return hint, Hints.SOURCE end
    else
        local hint = self:database():wordHint(key, source)
        if hint and Definitions.conciseHint(hint, key) then
            return hint, source
        end
    end
    -- Inflected surfaces (for example "insulated") may have no glossary
    -- entry of their own. Resolve the same unambiguous OEWN alias used by
    -- automatic hints, but never let an alternate surface displace an exact
    -- glossary hit above.
    if Words.caseHint(key) then return end
    local labels = self:wordLabelHandle()
    local row = labels and labels:lookup(key)
    local canonical = row and row.canonical
    if type(canonical) ~= "string" or canonical == "" or canonical == key then return end
    if source == Hints.SOURCE then
        local hint = Hints.lookup(canonical)
        if hint then return hint, Hints.SOURCE end
        return
    end
    local hint = self:database():wordHint(canonical, source)
    if hint and Definitions.conciseHint(hint, canonical) then return hint, source end
end

function LexiRead:requestedHintFor(key)
    return self:hintFor(key) or Hints.lookup(key)
end

function LexiRead:requestWordHint(word)
    local key = Words.key(word)
    if key == "" or not self:requestedHintFor(key) then
        self:notify(_("No short definition is available for this word."), 4)
        return false
    end
    local store = self:database()
    store:requestHint(word)
    self.popup_key = nil
    self:updateMark(key, true)
    return true
end

function LexiRead:saveBundledDefinitions(key)
    local store = self:database()
    local threshold = store:getSetting("lookup_threshold") or 3
    local rows
    if key then
        local word = store:getWord(key)
        if not word or word.status ~= "tracked" then return end
        -- Persist the one word the user just looked up. Threshold controls
        -- marks/cards; the saved definition is useful immediately in Profile.
        rows = { { key = key } }
    else
        rows = store:query([[SELECT key FROM words
            WHERE status = 'tracked' AND lookup_count >= ?
              AND NOT EXISTS (SELECT 1 FROM definitions
                              WHERE word_key = words.key AND dictionary = ?);]], threshold, Hints.SOURCE)
    end
    local built = 0
    for _, row in ipairs(rows) do
        local hint = Hints.lookup(row.key)
        if hint then
            store:saveDefinition(row.key, Hints.SOURCE, hint, hint)
            built = built + 1
        end
    end
    return built
end

function LexiRead:createCards(key)
    local store = self:database()
    local source = self:hintDictionary()
    local dictionary = self:reviewDictionary()
    if not source and not dictionary then return end
    local built = source == Hints.SOURCE and self:saveBundledDefinitions(key) or 0
    local threshold, now = store:getSetting("lookup_threshold") or 3, os.time()
    if dictionary then store:createEligibleCards(threshold, dictionary, now, key) end
    if source and source ~= dictionary then store:createEligibleCards(threshold, source, now, key) end
    local fallback = self:defaultReviewDictionary()
    if fallback and fallback ~= dictionary then store:createEligibleCards(threshold, fallback, now, key) end
    return built
end

function LexiRead:prepareDefinitions(interactive)
    if self.definition_job then
        if interactive then self:notify(_("LexiRead is already preparing hints."), 3) end
        return
    end
    -- Create cards for definitions left by an interrupted earlier job. This
    -- also persists bundled hints before the native-dictionary batch path.
    local built = self:createCards() or 0
    local hint_source = self:hintDictionary()
    local function finish(cancelled, failed)
        self.definition_job, self.definition_step = nil, nil
        self:refreshOverlay(true)
        if not interactive or failed then return end
        local text
        if cancelled then
            text = _("Preparing hints was cancelled.")
        elseif not hint_source then
            text = _("Choose a definition dictionary in Word Wise first.")
        elseif built == 0 then
            text = _("No new hints were found for earlier lookups.")
        else
            text = T(N_("%1 hint prepared for earlier lookups.", "%1 hints prepared for earlier lookups.", built), built)
        end
        self:notify(text, 4)
    end
    local sources = self:definitionSources()
    local review_source = self:reviewDictionary()
    if #sources == 0 or not self.dictionary or not self.dictionary.rawSdcv then
        finish()
        return
    end
    local store = self:database()
    local threshold = store:getSetting("lookup_threshold") or 3
    local source_index, cursor = 1, ""
    local token = {}
    self.definition_job = token
    local function step()
        if self.definition_job ~= token then return end
        Trapper:wrap(function()
            local source = sources[source_index]
            local outcome = self:run(function()
                local rows, following = store:missingDefinitions(
                    source, threshold, DICTIONARY_BATCH, cursor, interactive and hint_source == source,
                    source == review_source)
                if #rows == 0 then return {} end
                local words = {}
                for index, row in ipairs(rows) do words[index] = row.label end
                local cancelled, results = self.dictionary:rawSdcv(words, { source }, false, false)
                if cancelled or self.definition_job ~= token then return { cancelled = true } end
                if not results then return {} end
                built = built + store:transaction(function()
                    local count = 0
                    for index, row in ipairs(rows) do
                        local definition, hint, entry = Definitions.find(results[index], source, row.key)
                        if definition then
                            store:saveDefinition(row.key, source, definition, hint, entry)
                            if hint and hint_source == source then count = count + 1 end
                        end
                    end
                    return count
                end)
                return { following = following }
            end, interactive)
            if self.definition_job ~= token then return end
            if outcome and outcome.following then
                cursor = outcome.following
                UIManager:scheduleIn(0.4, step)
            elseif outcome and not outcome.cancelled and source_index < #sources then
                source_index, cursor = source_index + 1, ""
                UIManager:scheduleIn(0.4, step)
            else
                self:createCards()
                finish(outcome and outcome.cancelled, not outcome)
            end
        end)
    end
    self.definition_step = step
    UIManager:nextTick(step)
end

function LexiRead:onInlineTap(gesture, hit)
    local position = gesture.pos
    if not self.overlay or not position or not self.dictionary then return end
    hit = hit or self.overlay:hit(position.x, position.y)
    if not hit then return end
    if Device:canExternalDictLookup() and G_reader_settings:isTrue("external_dict_lookup") then
        self:notify(_("Select KOReader's local dictionary mode to open inline lookups."))
        return true
    end
    self:run(function()
        self:trackLookup(Lookup.fromInline(self.ui, os.time(), hit), true)
    end)
    return self.dictionary:onLookupWord(hit.text, true, hit.boxes)
end

function LexiRead:onReaderReady()
    Compat.keepZenDictionaryButtons(self.ui, BUTTON_ID, KNOWN_BUTTON_ID, UNKNOWN_BUTTON_ID)
    if not self.update_startup_checked then
        self.update_startup_checked = true
        self:run(function() require("lexiread/update/ui").startup(self) end)
        self:run(function() require("lexiread/update/ui").maybe_auto(self) end)
    end
    self:run(function() self:database() end)
    if self:hintDictionary() == Hints.SOURCE and not self.bundled_hints_ready then
        self:run(function()
            self:createCards()
            self.bundled_hints_ready = true
        end)
    end
    if not self.ui.rolling or not self.view.registerViewModule
        or not self.document.file:lower():match("%.epub$") then return end

    self.overlay = Overlay.new(self.document, Blitbuffer.COLOR_BLACK, math.max(1, Screen:scaleBySize(1)),
        function(err) logger.warn("LexiRead overlay:", err) end)
    self.overlay.reader_highlight = self.ui.highlight
    self.view:registerViewModule(self.name, self.overlay)
    self.inline_zones = {{
        id = "lexiread_lookup",
        ges = "tap",
        screen_zone = { ratio_x = 0, ratio_y = 0, ratio_w = 1, ratio_h = 1 },
        overrides = { "tap_forward", "tap_backward", "readermenu_tap", "readermenu_ext_tap",
            "readerconfigmenu_tap", "readerconfigmenu_ext_tap", "tap_top_right_corner", "readerfooter_tap" },
        handler = function(gesture) return self:onInlineTap(gesture) end,
    }}
    self.ui:registerTouchZones(self.inline_zones)
    Compat.forwardInlineTaps(self.ui,
        function(x, y) return self.overlay and self.overlay:hit(x, y) end,
        function(gesture, hit) return self:onInlineTap(gesture, hit) end)
    self:run(function()
        self:refreshOverlay()
        if self:database():getSetting("history_imported") then self:prepareDefinitions() end
    end)
end

function LexiRead:wordLabelHandle()
    if self.word_labels ~= nil then return self.word_labels or nil end
    local handle = WordLabels.open(self.plugin_root)
    self.word_labels = handle or false
    return handle
end

function LexiRead:wordLabelsAvailable()
    return self:wordLabelHandle() ~= nil
end

local DENSITY_MIGRATION = { [1] = 6, [2] = 5, [3] = 4 }

local function valid_option_index(key, value)
    local index = tonumber(value)
    if index and Navigation.OPTIONS[key][index] then return index end
end

function LexiRead:autoHintSettings()
    local min_band_index = valid_option_index("auto_hint_min_band",
        self:setting("auto_hint_min_band"))
    if not min_band_index then
        local old = tonumber(self:setting("auto_hint_density"))
        min_band_index = old and DENSITY_MIGRATION[old] or 5
    end
    local density_index = valid_option_index("auto_line_density",
        self:setting("auto_line_density")) or 2
    local selection_index = valid_option_index("auto_hint_selection",
        self:setting("auto_hint_selection")) or 1
    return {
        min_band = Navigation.option("auto_hint_min_band", min_band_index).value,
        include_specialist = self:setting("auto_hint_include_specialist", 1) == 1 and 1 or 0,
        line_density = Navigation.option("auto_line_density", density_index).value,
        min_band_index = min_band_index,
        line_density_index = density_index,
        selection_index = selection_index,
        selection = Navigation.option("auto_hint_selection", selection_index).value,
    }
end

function LexiRead:hintProfilePath(kind)
    if self.hint_profile_paths and self.hint_profile_paths[kind] then
        return self.hint_profile_paths[kind]
    end
    return HintSelection.profilePath(kind, self.plugin_root, self.settings_dir)
end

function LexiRead:reportHintProfileError(err)
    logger.warn("LexiRead hint selection profile:", err)
    self.hint_profile_error = err
    if self.notified_hint_profile_error ~= err then
        self.notified_hint_profile_error = err
        self:notify(T(_("Hint selection profile could not be used: %1. Using the standard rules."),
            tostring(err)), 5)
    end
end

function LexiRead:reviewSettings()
    local function optionValue(key, default)
        return Navigation.option(key, self:setting(key)).value
            or Navigation.option(key, default).value
    end
    return {
        new_per_day = optionValue("review_new_per_day", 7),
        day_start = optionValue("review_day_start", 1),
        order = optionValue("review_order", 1),
        session_size = optionValue("review_session_size", 1),
        dictionary = self:setting("review_dictionary", ""),
        show_context = self:setting("review_show_context", 1),
        show_dictionary = self:setting("review_show_dictionary", 1),
        show_hint = self:setting("review_show_hint", 0),
        card_mode = optionValue("review_card_mode", 1),
        retention = optionValue("review_target_retention", 3),
        max_interval = optionValue("review_max_interval", 5),
        again_seconds = optionValue("review_again_minutes", 2) * 60,
        undo_depth = optionValue("review_undo_depth", 2),
        show_intervals = self:setting("review_show_intervals", 1),
    }
end
function LexiRead:buildAutoHints()
    local source = self:hintDictionary()
    if self:setting("auto_hints", 1) ~= 1
        or self:setting("overlay_hints", 1) == 0
        or not source then
        self.auto_hints = nil
        return
    end
    local labels = self:wordLabelHandle()
    if not labels then
        self.auto_hints = nil
        return
    end
    local settings = self:autoHintSettings()
    local profile
    self.hint_profile_error = nil
    if settings.selection == "experimental" or settings.selection == "custom" then
        local loaded, err = HintSelection.loadFile(self:hintProfilePath(settings.selection))
        if loaded then
            profile = loaded
            self.hint_profile_path = self:hintProfilePath(settings.selection)
        else
            self:reportHintProfileError(err or "invalid profile")
        end
    end
    local disabled = {}
    for _, row in ipairs(self:database():query(
        "SELECT key FROM words WHERE status <> 'tracked';")) do
        disabled[row.key] = true
    end
    local resolved = {}
    local function lookup(key, surface)
        if type(key) ~= "string" or key == "" or disabled[key]
            or Words.caseHint(surface) then return end
        local normalized = Words.key(key)
        if normalized == "" or disabled[normalized] then return end
        local cached = resolved[normalized]
        if cached ~= nil then return cached or nil end
        local row, err = labels:lookup(normalized)
        if err then return nil end
        local record
        -- AutoHints.classify and the known/hidden/case/missing-label filters
        -- above are mandatory in every mode. A profile may only filter or
        -- rank the surviving rows.
        if row and AutoHints.classify(row, settings) then
            local selected = true
            local score
            if profile then
                score, selected = HintSelection.decide(row, profile)
            end
            if selected then
                record = {
                    key = normalized, canonical = row.canonical,
                    band = row.band, specialist = row.specialist,
                    score = score,
                }
            end
        end
        resolved[normalized] = record or false
        return record
    end
    local auto = {
        lookup = lookup,
        disabled = disabled,
        line_density = settings.line_density,
        hint = function(key, canonical, surface)
            surface = surface or key
            local hint = self:hintFor(surface)
            if not hint and canonical and canonical ~= surface then
                hint = self:hintFor(canonical)
            end
            if not hint then
                hint = Hints.lookup(surface)
                if not hint and canonical and canonical ~= surface then
                    hint = Hints.lookup(canonical)
                end
            end
            return hint
        end,
    }
    self.auto_hints = auto
    return auto
end

function LexiRead:refreshOverlay(redraw)
    if not self.overlay then return end
    local store = self:database()
    local enabled = store:getSetting("overlay_enabled") ~= 0
    self.threshold = store:getSetting("lookup_threshold") or 3
    local source = self:hintDictionary()
    local style = store:getSetting("overlay_underline") ~= 0 and STYLE_IDS[store:getSetting("overlay_style") or 1]
    local hint_position = store:getSetting("overlay_hints") ~= 0 and HINT_POSITIONS[store:getSetting("hint_position") or 1]
    local eligible, requested = {}, {}
    if enabled then
        for key in pairs(store:eligible(self.threshold, source)) do
            -- Keep the mark even when no complete hint is available.
            eligible[key] = self:hintFor(key) or true
        end
        for _, word in ipairs(store:requestedHints()) do
            eligible[word.key] = self:requestedHintFor(word.key) or eligible[word.key]
            requested[word.key] = true
        end
    end
    local automatic
    if enabled and hint_position then automatic = self:buildAutoHints() end
    if not automatic then self.auto_hints = nil end
    local gap = Navigation.hint_spacing(store:getSetting("hint_spacing")).gap
    local appearance = {
        face = Navigation.option("hint_font", store:getSetting("hint_font")).value,
        size = Navigation.option("hint_font_size", store:getSetting("hint_font_size")).value,
        style = Navigation.option("hint_visual_style", store:getSetting("hint_visual_style")).value,
    }
    self.overlay:configure(enabled, style or nil, eligible, hint_position or nil, automatic, gap, appearance, requested)
    if redraw then UIManager:setDirty(self.ui.dialog, "ui") end
end

function LexiRead:autoHintFor(key)
    local auto = self.auto_hints
    if not auto or auto.disabled[key] then return end
    local record = auto.lookup(key)
    if not record then return end
    local hint = auto.hint(record.key, record.canonical)
    if hint then return hint, record end
end

function LexiRead:updateMark(key, redraw)
    if not self.overlay or not self.overlay.enabled then return end
    local row = self:database():getWord(key)
    local auto_changed = false
    if self.overlay.auto_disabled then
        local disabled = row and row.status ~= "tracked" or nil
        if self.overlay.auto_disabled[key] ~= disabled then
            self.overlay.auto_disabled[key] = disabled
            auto_changed = true
        end
    end
    local requested = row and row.status == "tracked" and row.hint_requested == 1 or nil
    local request_changed = self.overlay.requested[key] ~= requested
    self.overlay.requested[key] = requested
    local marker
    if row and row.status == "tracked" then
        if row.hint_requested == 1 then marker = self:requestedHintFor(key) end
        if not marker and row.lookup_count >= self.threshold then marker = self:hintFor(key) or true end
    end
    if self.overlay.eligible[key] == marker then
        if auto_changed or request_changed then
            self.overlay:resetLayout()
            if redraw then UIManager:setDirty(self.ui.dialog, "ui") end
        end
        return
    end
    self.overlay.eligible[key] = marker
    if key:find(" ", 1, true) then
        self.overlay:refreshPhrases()
    else
        self.overlay:resetLayout()
    end
    if redraw then UIManager:setDirty(self.ui.dialog, "ui") end
end

function LexiRead:invalidatePage()
    if self.overlay then self.overlay:resetLayout() end
end

LexiRead.onPageUpdate = LexiRead.invalidatePage
LexiRead.onPosUpdate = LexiRead.invalidatePage
LexiRead.onSetDimensions = LexiRead.invalidatePage
LexiRead.onSetViewMode = LexiRead.invalidatePage

function LexiRead:cancelDefinitionJob()
    self.definition_job = nil
    if self.definition_step then
        UIManager:unschedule(self.definition_step)
        self.definition_step = nil
    end
end

function LexiRead:onCloseDocument()
    self:cancelDefinitionJob()
    Compat.releaseInlineTaps(self.ui)
    if self.inline_zones then self.ui:unRegisterTouchZones(self.inline_zones) end
    if self.overlay and self.view.view_modules[self.name] == self.overlay then
        self.view.view_modules[self.name] = nil
    end
    self.overlay = nil
    if self.dictionary and self.dictionary.onLookupWord == self.lookup_wrapper then
        self.dictionary.onLookupWord = self.original_lookup
    end
    if self.dictionary and self.dictionary.showDict == self.show_wrapper then
        self.dictionary.showDict = self.original_show_dict
    end
    if self.dictionary and self.dictionary._dict_buttons then
        self.dictionary._dict_buttons[BUTTON_ID] = nil
        self.dictionary._dict_buttons[KNOWN_BUTTON_ID] = nil
        self.dictionary._dict_buttons[UNKNOWN_BUTTON_ID] = nil
    end
    self.dictionary = nil
    self:onCloseWidget()
end

function LexiRead:onCloseWidget()
    Hints.close()
    if self.word_labels then
        self.word_labels:close()
    end
    self.word_labels = nil
    local store = self.store
    self.store = nil
    if store then self:run(function() store:close() end) end
end

function LexiRead:importHistory()
    local db = self:database()
    if db:getSetting("history_imported") then
        self:notify(_("The KOReader dictionary history has already been imported."))
        return
    end
    local path = self.settings_dir .. "/lookup_history.lua"
    local mode, attr_error, code = lfs.attributes(path, "mode")
    if not mode and code == 2 then
        self:notify(_("KOReader has no saved dictionary history."))
        return
    end
    if mode ~= "file" then error(attr_error or "History path is not a file") end
    local file = assert(io.open(path, "rb"))
    local input, read_error = file:read(History.MAX_BYTES + 1)
    file:close()
    if read_error then error(read_error) end
    local entries = History.parse(input or "")
    local added, status = db:importHistory(entries)
    self.popup_key = nil
    self:refreshOverlay(true)
    self:createCards()
    self:prepareDefinitions()
    if status == "already_imported" then
        self:notify(_("The KOReader dictionary history has already been imported."))
    else
        self:notify(T(_("Imported lookup records: %1"), added))
    end
end

function LexiRead:setting(key, default)
    return self:run(function() return self:database():getSetting(key) end) or default
end

function LexiRead:changeSetting(key, value)
    self:run(function()
        self:database():setSetting(key, value)
        if key == "auto_hint_selection" then
            self.hint_profile_error = nil
            self.notified_hint_profile_error = nil
        end
        self:refreshOverlay(true)
        if key == "lookup_threshold" or key == "hint_dictionary" or key == "review_dictionary" then
            self:cancelDefinitionJob()
            self:prepareDefinitions()
        end
    end, true)
end

function LexiRead:dictionaryMenu()
    local dictionaries = {
        {
            text = _("LexiRead glossary (built in)"),
            keep_open = true,
            checked_func = function() return self:setting("hint_dictionary", "") == Hints.SOURCE end,
            callback = function() self:changeSetting("hint_dictionary", Hints.SOURCE) end,
        },
        {
            text = _("None (turn off hints)"),
            keep_open = true,
            checked_func = function() return self:setting("hint_dictionary", "") == "" end,
            callback = function() self:changeSetting("hint_dictionary", "") end,
        },
    }
    local seen = {}
    local dictionary = self.dictionary or self.ui.dictionary
    for name_index, name in ipairs(dictionary and dictionary.enabled_dict_names or {}) do
        if not seen[name] then
            seen[name] = true
            dictionaries[#dictionaries + 1] = {
                text = name,
                keep_open = true,
                checked_func = function() return self:setting("hint_dictionary", "") == name end,
                callback = function() self:changeSetting("hint_dictionary", name) end,
            }
        end
    end
    if #dictionaries == 2 then
        dictionaries[#dictionaries + 1] = {
            text = _("No English–English dictionary is enabled"),
            callback = function()
                self:notify(_("Enable an English–English dictionary in KOReader's dictionary settings, then reopen this menu."), 3)
            end,
        }
    end
    return dictionaries
end

function LexiRead:lexireadHubItems()
    local Help = require("lexiread/help")
    local state = self:menuState()
    local model = Navigation.root(state)
    local items = {}
    local function add(row, callback, enabled, separator)
        local item = {
            id = row.id, text = Navigation.menu_text(row), callback = callback,
            enabled = enabled ~= false, separator = separator,
        }
        items[#items + 1] = Help.attach(item, row.text, row.help_body)
    end
    for row_index, row in ipairs(model) do
        if row.id == "review" then
            add(row, function() require("lexiread/review").show(self) end)
        elseif row.id == "review_settings" then
            local item = Help.attach({
                id = row.id, text = row.text,
                sub_item_table_func = function() return self:reviewSettingsMenu() end,
            }, row.text, row.help_body)
            items[#items + 1] = item
        elseif row.id == "words" then
            add(row, function() Library.show(self) end)
        elseif row.id == "book" then
            add(row, function() require("lexiread/bookstats").show(self) end, row.enabled, true)
        elseif row.id == "wordwise" then
            local item = Help.attach({
                id = row.id, text = Navigation.menu_text(row),
                sub_item_table_func = function() return self:wordwiseMenu(row.children) end,
            }, row.text, row.help_body)
            items[#items + 1] = item
        elseif row.id == "history" then
            local item = Help.attach({
                id = row.id, text = row.text,
                sub_item_table_func = function() return self:historyMenu(row.children) end,
            }, row.text, row.help_body)
            items[#items + 1] = item
        elseif row.id == "about" then
            local item = Help.attach({
                id = row.id, text = row.text,
                sub_item_table_func = function()
                    return require("lexiread/update/ui").aboutMenu(self)
                end,
            }, row.text, row.help_body)
            items[#items + 1] = item
        end
    end
    for _, item in ipairs(items) do
        local action = item.callback
        if action then item.callback = function() self:run(action, true) end end
    end
    return items
end

function LexiRead:showLexiReadMenu()
    -- Back returns to the same native menu location users open from
    -- KOReader, not to a separate floating settings dialog.
    local menu = self.ui and self.ui.menu
    if not (menu and menu.onShowMenu) then return Hub.show(self) end
    if not menu.tab_item_table and menu.setUpdateItemTable then menu:setUpdateItemTable() end
    local target = menu.menu_items and menu.menu_items.lexiread
    local function findPath(items, prefix)
        for index, item in ipairs(items or {}) do
            local path = prefix .. "." .. index
            if item == target or item.id == "lexiread" then return path end
            local found = findPath(item.sub_item_table, path)
            if found then return found end
        end
    end
    local path, tab
    if target then
        for tab_index, items in ipairs(menu.tab_item_table or {}) do
            path = findPath(items, tostring(tab_index))
            if path then tab = tab_index break end
        end
    end
    if path then
        menu:onShowMenu()
        local container = menu.menu_container and menu.menu_container[1]
        if container then
            if container.bar and container.bar.switchToTab then container.bar:switchToTab(tab) end
            if container.switchMenuTab then container:switchMenuTab(tab) end
            -- openMenu resolves lazy sub_item_table_func entries and lands on
            -- LexiRead instead of only selecting the top-level Tools tab.
            if container.openMenu then container:openMenu(path, false) end
        end
        return container
    end
    -- ZenOS can move LexiRead out of the stock tab tree into its App
    -- Launcher. Returning the root tab here would strand Back on a menu
    -- that has none of the LexiRead entries.
    if menu.menu_container and menu.onCloseReaderMenu then menu:onCloseReaderMenu() end
    local ok, scanner = pcall(require, "modules/menu/app_launcher/plugin_scan")
    if ok and scanner and scanner.resolve and scanner.SUBMENU then
        local resolved, open = pcall(scanner.resolve, "lexiread", scanner.SUBMENU)
        if resolved and type(open) == "function" then
            local ok_open, launcher = pcall(open)
            if ok_open and launcher then return launcher end
            return UIManager:getTopmostVisibleWidget()
        end
    end
    return Hub.show(self)
end

function LexiRead:reviewDueCount()
    local now = os.time()
    return self:run(function()
        return self:database():dueCount(now, self:reviewStartOfDay(now), self:reviewSettings().new_per_day)
    end) or 0
end

function LexiRead:reviewStartOfDay(now)
    return Schedule.startOfDay(now, self:reviewSettings().day_start)
end

function LexiRead:newCardsWaiting()
    local now = os.time()
    return self:run(function() return self:database():newCardsWaiting(now) end) or 0
end

function LexiRead:vocabularyCount()
    return self:run(function() return self:database():wordCount() end) or 0
end

function LexiRead:bookLineSpacing()
    local font = self.ui and self.ui.font
    if font and font.onSetLineSpace and font.configurable then
        return font.configurable.line_spacing
    end
end

function LexiRead:menuState()
    local auto = self:autoHintSettings()
    return {
        due = self:reviewDueCount(),
        waiting = self:newCardsWaiting(),
        words = self:vocabularyCount(),
        has_document = self.document ~= nil,
        dictionary = self:hintDictionary() or "",
        overlay_enabled = self:setting("overlay_enabled", 1),
        overlay_hints = self:setting("overlay_hints", 1),
        overlay_underline = self:setting("overlay_underline", 1),
        hint_position = self:setting("hint_position", 1),
        hint_spacing = self:setting("hint_spacing", Navigation.DEFAULT_HINT_SPACING),
        book_line_spacing = self:bookLineSpacing(),
        threshold = self:setting("lookup_threshold", 3),
        mark_style = self:setting("overlay_style", 1),
        reopen_known = self:setting("reopen_known", 1),
        auto_hints = self:setting("auto_hints", 1),
        auto_hint_min_band = auto.min_band_index,
        auto_hint_include_specialist = auto.include_specialist,
        auto_line_density = auto.line_density_index,
        auto_hint_selection = auto.selection_index,
        contextual_sense = self:setting("contextual_sense", 1),
        word_labels_available = self:wordLabelsAvailable(),
        history_imported = self:setting("history_imported", 0) == 1,
    }
end


function LexiRead:wordwiseState()
    return Navigation.wordwise_state({
        dictionary = self:hintDictionary() or "",
        overlay_enabled = self:setting("overlay_enabled", 1),
    })
end

function LexiRead:wordwiseSettingsState()
    local auto = self:autoHintSettings()
    return {
        dictionary = self:hintDictionary() or "",
        overlay_enabled = self:setting("overlay_enabled", 1),
        overlay_hints = self:setting("overlay_hints", 1),
        book_line_spacing = self:bookLineSpacing(),
        overlay_underline = self:setting("overlay_underline", 1),
        auto_hints = self:setting("auto_hints", 1),
        auto_hint_min_band = auto.min_band_index,
        auto_hint_include_specialist = auto.include_specialist,
        auto_line_density = auto.line_density_index,
        auto_hint_selection = auto.selection_index,
        contextual_sense = self:setting("contextual_sense", 1),
        word_labels_available = self:wordLabelsAvailable(),
    }
end

function LexiRead:thresholdMenu()
    local rows = {}
    for threshold_index, threshold in ipairs({ 1, 2, 3, 5, 10 }) do
        rows[#rows + 1] = {
            text = tostring(threshold),
            keep_open = true,
            checked_func = function() return self:setting("lookup_threshold", 3) == threshold end,
            callback = function() self:changeSetting("lookup_threshold", threshold) end,
        }
    end
    return rows
end

function LexiRead:wordwiseChoiceMenu(key, changed_callback)
    local rows = {}
    for index, option in ipairs(Navigation.OPTIONS[key]) do
        rows[index] = {
            text = option.label, radio = true, keep_open = true,
            checked_func = function()
                local current = self:setting(key)
                if key == "auto_hint_min_band" or key == "auto_line_density" then
                    current = self:autoHintSettings()[key == "auto_hint_min_band"
                        and "min_band_index" or "line_density_index"]
                end
                return Navigation.option(key, current) == option
            end,
            callback = function()
                self:changeSetting(key, index)
                if changed_callback then changed_callback(index) end
            end,
        }
    end
    return rows
end


function LexiRead:styleMenu()
    local rows = {}
    for index, label in ipairs(STYLES) do
        rows[#rows + 1] = {
            text = label,
            keep_open = true,
            checked_func = function() return self:setting("overlay_style", 1) == index end,
            callback = function() self:changeSetting("overlay_style", index) end,
        }
    end
    return rows
end

function LexiRead:positionMenu()
    local rows = {}
    for index, label in ipairs({ _("Above the word"), _("Below the word") }) do
        rows[#rows + 1] = {
            text = label,
            keep_open = true,
            checked_func = function() return self:setting("hint_position", 1) == index end,
            callback = function() self:changeSetting("hint_position", index) end,
        }
    end
    return rows
end

function LexiRead:hintSpacingMenu()
    local rows = {}
    for index, option in ipairs(Navigation.HINT_SPACING) do
        rows[index] = {
            text = option.label, radio = true, keep_open = true,
            checked_func = function()
                return Navigation.hint_spacing(self:setting("hint_spacing")) == option
            end,
            callback = function() self:changeSetting("hint_spacing", index) end,
        }
    end
    return rows
end

function LexiRead:bookLineSpacingMenu()
    local rows = {}
    for index, spacing in ipairs({ 100, 125, 150, 175, 200 }) do
        rows[index] = {
            text = T(_("%1%"), spacing), radio = true, keep_open = true,
            checked_func = function() return self:bookLineSpacing() == spacing end,
            callback = function()
                local current = self:bookLineSpacing()
                if not current or current == spacing then return end
                if self.overlay then self.overlay:resetLayout() end
                self.ui.font:onSetLineSpace(spacing)
            end,
        }
    end
    return rows
end

function LexiRead:toggleItem(row, key, default)
    return {
        text = row.text,
        keep_open = true,
        checked_func = function() return self:setting(key, default) == 1 end,
        callback = function() self:changeSetting(key, 1 - self:setting(key, default)) end,
    }
end

function LexiRead:wordwiseMenu(rows)
    local menu = {}
    for row_index, row in ipairs(rows) do
        local item
        local id = row.id
        if row.children then
            item = {
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({
                        text = row.text,
                        mandatory = Navigation.wordwise_group_state(self:wordwiseSettingsState(), id),
                    })
                end,
                sub_item_table = self:wordwiseMenu(row.children),
            }
        elseif row.id == "show_wordwise" then
            item = self:toggleItem(row, "overlay_enabled", 1)
        elseif row.id == "dictionary" then
            item = {
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({ text = row.text, mandatory = self:hintDictionaryLabel() })
                end,
                sub_item_table_func = function() return self:dictionaryMenu() end,
            }
        elseif row.id == "show_hints" then
            item = self:toggleItem(row, "overlay_hints", 1)
        elseif row.id == "position" then
            item = {
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({
                        text = row.text,
                        mandatory = self:setting("hint_position", 1) == 2 and _("Below") or _("Above"),
                    })
                end,
                sub_item_table = self:positionMenu(),
            }
        elseif row.id == "hint_spacing" then
            item = {
                text = row.text,
                text_func = function()
                    local spacing = Navigation.hint_spacing(self:setting("hint_spacing"))
                    return Navigation.menu_text({ text = row.text, mandatory = spacing.label })
                end,
                sub_item_table = self:hintSpacingMenu(),
            }
        elseif row.id == "book_line_spacing" then
            item = {
                text = row.text,
                text_func = function()
                    local spacing = self:bookLineSpacing()
                    return Navigation.menu_text({
                        text = row.text, mandatory = spacing and T(_("%1%"), spacing),
                    })
                end,
                sub_item_table = self:bookLineSpacingMenu(),
            }
        elseif row.id == "threshold" then
            item = {
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({
                        text = row.text, mandatory = tostring(self:setting("lookup_threshold", 3)),
                    })
                end,
                sub_item_table = self:thresholdMenu(),
            }
        elseif row.id == "mark_words" then
            item = self:toggleItem(row, "overlay_underline", 1)
        elseif row.id == "mark_style" then
            item = {
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({
                        text = row.text,
                        mandatory = STYLES[self:setting("overlay_style", 1)] or STYLES[1],
                    })
                end,
                sub_item_table = self:styleMenu(),
            }
        elseif row.id == "auto_show" then
            item = self:toggleItem(row, "auto_hints", 1)
        elseif Navigation.OPTIONS[id] then
            item = {
                text = row.text,
                text_func = function()
                    local current = self:setting(id)
                    if id == "auto_hint_min_band" then
                        current = self:autoHintSettings().min_band_index
                    elseif id == "auto_line_density" then
                        current = self:autoHintSettings().line_density_index
                    end
                    return Navigation.menu_text({
                        text = row.text,
                        mandatory = Navigation.option(id, current).label,
                    })
                end,
                sub_item_table = self:wordwiseChoiceMenu(id),
            }
        elseif row.id == "auto_hint_include_specialist" then
            item = self:toggleItem(row, "auto_hint_include_specialist", 1)
        elseif row.id == "resume" then
            item = self:toggleItem(row, "reopen_known", 1)
        end
        if item then
            item.id = id
            item.help_text = row.help_text or row.help_body
            item.help_title = row.text
            item.help_body = row.help_body
            item.enabled_func = function()
                return Navigation.wordwise_enabled(self:wordwiseSettingsState(), id)
            end
            menu[#menu + 1] = item
        end
    end
    return menu
end
function LexiRead:reviewSettingsMenu()
    local Help = require("lexiread/help")
    local menu = {}
    local function attach(item, row)
        return Help.attach(item, row.text, row.help_body)
    end
    local function choiceMenu(key)
        local rows = {}
        for index, option in ipairs(Navigation.OPTIONS[key]) do
            rows[index] = {
                text = option.label, radio = true, keep_open = true,
                checked_func = function()
                    return Navigation.option(key, self:setting(key)) == option
                end,
                callback = function() self:changeSetting(key, index) end,
            }
        end
        return rows
    end
    local function toggle(key, default)
        default = default or 1
        return {
            keep_open = true,
            checked_func = function() return self:setting(key, default) == 1 end,
            callback = function() self:changeSetting(key, 1 - self:setting(key, default)) end,
        }
    end
    local function dictionaryMenu()
        local rows = {{
            text = _("Follow Word Wise"), keep_open = true,
            checked_func = function() return self:setting("review_dictionary", "") == "" end,
            callback = function() self:changeSetting("review_dictionary", "") end,
        }}
        local dictionary = self.dictionary or self.ui and self.ui.dictionary
        for _, name in ipairs(dictionary and dictionary.enabled_dict_names or {}) do
            rows[#rows + 1] = {
                text = name, keep_open = true,
                checked_func = function() return self:setting("review_dictionary", "") == name end,
                callback = function() self:changeSetting("review_dictionary", name) end,
            }
        end
        local help = _("Use this dictionary for full review answers.")
        for _, row in ipairs(rows) do
            Help.attach(row, row.text, help)
        end
        return rows
    end
    for _, row in ipairs(Navigation.review_rows(self:menuState())) do
        local group = row
        if row.children then
            menu[#menu + 1] = attach({
                text = row.text,
                text_func = function()
                    return Navigation.menu_text({
                        text = group.text,
                        mandatory = Navigation.option(
                            group.id == "review_daily" and "review_new_per_day"
                            or group.id == "review_answer" and "review_card_mode"
                            or group.id == "review_intervals" and "review_target_retention"
                            or "review_undo_depth", self:setting(
                            group.id == "review_daily" and "review_new_per_day"
                            or group.id == "review_answer" and "review_card_mode"
                            or group.id == "review_intervals" and "review_target_retention"
                            or "review_undo_depth")).label,
                    })
                end,
                sub_item_table = (function()
                    local children = {}
                    for _, child in ipairs(group.children) do
                        local entry = child
                        local item
                        if entry.id == "review_dictionary" then
                            item = { text = entry.text, sub_item_table_func = dictionaryMenu }
                        elseif entry.id == "review_show_context" then
                            item = toggle("review_show_context")
                        elseif entry.id == "review_show_dictionary" then
                            item = toggle("review_show_dictionary")
                        elseif entry.id == "review_show_hint" then
                            item = toggle("review_show_hint", 0)
                        elseif entry.id == "review_show_intervals" then
                            item = toggle("review_show_intervals")
                        else
                            item = {
                                text = entry.text,
                                text_func = function()
                                    return Navigation.menu_text({
                                        text = entry.text,
                                        mandatory = Navigation.option(entry.id, self:setting(entry.id)).label,
                                    })
                                end,
                                sub_item_table = choiceMenu(entry.id),
                            }
                        end
                        item.text = entry.text
                        Help.attach(item, entry.text, entry.help_body)
                        children[#children + 1] = item
                    end
                    return children
                end)(),
            }, group)
        end
    end
    return menu
end

function LexiRead:historyMenu(rows)
    local Help = require("lexiread/help")
    local menu = {}
    for row_index, row in ipairs(rows) do
        local item
        if row.id == "import" then
            item = {
                text = row.text,
                text_func = function()
                    return self:setting("history_imported", 0) == 1
                        and _("KOReader history imported") or _("Import KOReader history")
                end,
                keep_open = true,
                enabled_func = function() return self:setting("history_imported", 0) ~= 1 end,
                callback = function() self:run(function() self:importHistory() end, true) end,
            }
        elseif row.id == "build" then
            item = {
                text = row.text,
                keep_open = true,
                enabled_func = function() return self.document ~= nil end,
                callback = function() self:run(function() self:prepareDefinitions(true) end, true) end,
            }
        end
        if item then
            Help.attach(item, row.text, row.help_body)
            menu[#menu + 1] = item
        end
    end
    return menu
end

function LexiRead:addToMainMenu(items)
    items.lexiread = {
        text = _("LexiRead"),
        sorting_hint = "tools",
        text_func = function()
            local due = self:reviewDueCount()
            return due > 0 and T(_("LexiRead (%1 due)"), due) or _("LexiRead")
        end,
        sub_item_table_func = function()
            return self:lexireadHubItems()
        end,
    }
end

return LexiRead
