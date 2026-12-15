local Blitbuffer = require("ffi/blitbuffer")
local Font = require("ui/font")
local RenderText = require("ui/rendertext")
local Utf8 = require("ffi/util")
local Util = require("util")
local Words = require("lexiread/words")

local Overlay = {}
Overlay.__index = Overlay

local MAX_WORDS_SCANNED = 1400
local MAX_MARKED_WORDS = 64
local MAX_HINT_BYTES = 160
local MAX_LAYOUT_PIXELS = 240000
local DEFAULT_HINT_FONT_SIZE = 16
local MIN_HINT_FONT_SIZE = 12
local NEIGHBOR_GAP = 5
local PHRASE_KEY = {}

function Overlay.new(document, color, thickness, on_error)
    return setmetatable({
        document = document, color = color, thickness = thickness,
        on_error = on_error, eligible = {},
    }, Overlay)
end

function Overlay:resetLayout()
    self.page = nil
    self.rendered = nil
end

function Overlay:refreshPhrases()
    local phrases, phrase_words = {}, {}
    for key, value in pairs(self.eligible) do
        if key:find(" ", 1, true) then
            local hint = self.hint_position and type(value) == "string" and Words.clean(value)
            if self.style or (hint and hint ~= "" and #hint <= MAX_HINT_BYTES) then
                local node = phrases
                for token in key:gmatch("%S+") do
                    phrase_words[token:lower()] = true
                    node[token] = node[token] or {}
                    node = node[token]
                end
                node[PHRASE_KEY] = key
            end
        end
    end
    self.phrases = next(phrases) and phrases or nil
    self.phrase_words = next(phrase_words) and phrase_words or nil
    self:resetLayout()
end

-- Appearance provides a native font alias, a preferred nominal size and
-- a visual style (caret or plain). Unset values keep the default rendering.
function Overlay:configure(enabled, style, eligible, hint_position, automatic, hint_gap, appearance, requested)
    appearance = appearance or {}
    self.enabled = enabled
    self.style = style
    self.eligible = eligible
    self.requested = requested or {}
    self.hint_position = hint_position
    self.hint_gap = (hint_gap or 1) * self.thickness
    self.hint_caret = appearance.style ~= "plain"
    self.auto = automatic
    self.auto_disabled = automatic and automatic.disabled or {}
    self.failed = nil
    self:refreshPhrases()
    if enabled and hint_position then
        -- Font:getFace can open font files. Do it when settings change, outside paint.
        self.faces = {}
        local family = appearance.face or "smallinfofont"
        local preferred_size = appearance.size or DEFAULT_HINT_FONT_SIZE
        for size = preferred_size, MIN_HINT_FONT_SIZE, -2 do
            local face = Font:getFace(family, size)
            if face then self.faces[#self.faces + 1] = face end
        end
    end
end

local function clip(box, width, height)
    local left = math.max(0, math.floor(box.x))
    local top = math.max(0, math.floor(box.y))
    local right = math.min(width, math.ceil(box.x + box.w))
    local bottom = math.min(height, math.ceil(box.y + box.h))
    if right > left and bottom > top then
        return { x = left, y = top, w = right - left, h = bottom - top }
    end
end

local function byteAt(node, char_offset)
    if node.ascii then return char_offset + 1 end
    if node.char_offset > char_offset then
        node.char_offset, node.byte = 0, 1
    end
    while node.char_offset < char_offset do
        local _, last = node.text:find(Util.UTF8_CHAR_PATTERN, node.byte)
        if not last then return end
        node.char_offset = node.char_offset + 1
        node.byte = last + 1
    end
    return node.byte
end

local function wordText(document, start, finish, node)
    -- Visible word boundaries are confined to a text node. CRE uses character
    -- offsets in XPointers. Reading that node preserves the native selection,
    -- which getTextFromXPointers() replaces even with draw_selection=false.
    local path, first_char = start:match("^(.*)%.(%d+)$")
    if not path then path, first_char = start, 0 end
    local end_path, last_char = finish:match("^(.*)%.(%d+)$")
    if path ~= end_path then return end
    if node.path ~= path then
        node.path = path
        node.text = document:getTextFromXPointer(start)
        node.ascii = node.text and not node.text:find("[\128-\255]")
        node.char_offset, node.byte = 0, 1
    end
    if not node.text then return end
    local first_byte = byteAt(node, tonumber(first_char))
    local end_byte = byteAt(node, tonumber(last_char))
    if first_byte and end_byte then return node.text:sub(first_byte, end_byte - 1), first_byte, end_byte end
end

local function longestPhrase(phrases, tokens, index)
    local node = phrases[tokens[index].key:lower()]
    local key, end_index, base_ending
    for next_index = index + 1, #tokens do
        local token = tokens[next_index]
        if not node or not token.joined then break end
        local alternate = token.base_key and node[token.base_key:lower()]
        if alternate and alternate[PHRASE_KEY] then
            key, end_index, base_ending = alternate[PHRASE_KEY], next_index, true
        end
        node = node[token.key:lower()]
        if not node then break end
        if node[PHRASE_KEY] then key, end_index, base_ending = node[PHRASE_KEY], next_index, false end
    end
    return key, end_index, base_ending
end

local contraction_suffixes = { t = true, s = true, d = true, m = true, re = true, ve = true, ll = true }

local function contractionSuffix(text, start)
    local boundary = text:find("[^A-Za-z]", start) or (#text + 1)
    return contraction_suffixes[text:sub(start, boundary - 1):lower()]
end

local function hasUnquotedPrefix(document, start, parent, node, first_byte)
    if not document.getPrevVisibleChar then return false end
    local cursor, offset, byte = start, tonumber(start:match("%.(%d+)$")), first_byte
    if not offset then return false end
    for _ = 1, 128 do
        local previous = document:getPrevVisibleChar(cursor)
        if not previous then return true end
        local path, previous_offset = previous:match("^(.*)%.(%d+)$")
        if not path then return false end
        if path:sub(1, #parent + 1) ~= parent .. "/" then return true end
        -- A preceding node may contain an opening quote; do not assume it is
        -- absent or scan an unbounded amount of another text node.
        if path ~= node.path or tonumber(previous_offset) ~= offset - 1 then return false end
        byte = byte - 1
        while byte > 0 do
            local value = node.text:byte(byte)
            if not value or value < 128 or value >= 192 then break end
            byte = byte - 1
        end
        if byte < 1 then return false end
        local char = node.text:sub(byte, byte)
        local curly = node.text:sub(byte, byte + 2)
        if char == "'" or char == '"' or curly == "‘" or curly == "’"
            or curly == "“" or curly == "”" then return false end
        cursor, offset = previous, offset - 1
    end
    return false
end

-- Only suppress a split negative contraction when CRE confirms that the
-- direct inline child is adjacent on the same rendered line.
local function splitNegativeSuffix(document, start, finish, text, node, first_byte, end_byte)
    if not (document.getNextVisibleChar and text and text:lower():match("n$")
        and end_byte and end_byte + 2 == #node.text and node.text:sub(end_byte, end_byte + 2) == "’") then return end
    if not first_byte then return end
    local parent = node.path:match("^(.-)/text%(%)%[%d+%]$")
    if not parent then return end
    if not hasUnquotedPrefix(document, start, parent, node, first_byte) then return end
    local next_start = document:getNextVisibleWordStart(start)
    local next_path = next_start and next_start:match("^(.*)%.0$")
    if not next_path or next_path:match("^(.-)/[%w]+/text%(%)$") ~= parent then return end
    local next_finish = document:getNextVisibleWordEnd(next_start)
    if not next_finish or wordText(document, next_start, next_finish, {}) ~= "t" then return end
    local after = document:getNextVisibleChar(finish)
    local adjacent = after and document:getNextVisibleChar(after)
    if not adjacent or document:compareXPointers(adjacent, next_start) ~= 0 then return end
    local left = document:getScreenBoxesFromPositions(start, finish, true)
    local quote = document:getScreenBoxesFromPositions(finish, after, true)
    local right = document:getScreenBoxesFromPositions(next_start, next_finish, true)
    local a, q, b = left and left[1], quote and quote[1], right and right[1]
    if not a or not q or not b or #left ~= 1 or #quote ~= 1 or #right ~= 1
        or a.y ~= q.y or q.y ~= b.y or q.x ~= a.x + a.w
        or b.x ~= q.x + q.w then return end
    return next_start
end


function Overlay:scan(first, last, width, height)
    local document = self.document
    local manual, automatic = {}, {}
    local tokens = self.phrases and {}
    local function addCandidate(key, text, start, finish, order, phrase)
        local value = self.eligible[key]
        if not value then
            if key ~= "" and self.hint_position and self.auto and self.auto.lookup and not self.auto_disabled[key] then
                local auto = self.auto.lookup(key, text)
                if auto then
                    -- Rank all automatic candidates before applying spacing and geometry limits.
                    automatic[#automatic + 1] = {
                        key = key, text = text, pos0 = start, pos1 = finish, order = order, auto = auto,
                    }
                end
            end
            return
        end
        if #manual >= MAX_MARKED_WORDS then return end
        local hint = self.hint_position and type(value) == "string" and Words.clean(value)
        if not self.style and (not hint or hint == "") then return end
        local original = document:getScreenBoxesFromPositions(start, finish, true)
        local whole = (phrase or #original == 1)
            and document:compareXPointers(start, first) ~= 1
            and (not last or document:compareXPointers(last, finish) ~= 1)
        local boxes = {}
        for _, box in ipairs(original) do
            local on_screen = clip(box, width, height)
            if on_screen then boxes[#boxes + 1] = on_screen end
            if not on_screen or on_screen.h ~= box.h or on_screen.w ~= box.w then whole = false end
        end
        if #boxes > 0 then
            manual[#manual + 1] = {
                key = key, text = text, pos0 = start, pos1 = finish, order = order, boxes = boxes,
                hint_text = whole and hint and #hint <= MAX_HINT_BYTES and hint or nil,
            }
        end
    end

    local node = {}
    local scanned, first_visible, suppressed_start = 0, true, nil
    local start = document:getPrevVisibleWordStart(first) or first
    for order = 1, MAX_WORDS_SCANNED do
        if scanned >= MAX_WORDS_SCANNED then break end
        if not start or (last and document:compareXPointers(start, last) ~= 1) then break end
        local finish = document:getNextVisibleWordEnd(start)
        if not finish or document:compareXPointers(start, finish) ~= 1 then break end
        scanned = scanned + 1
        if document:compareXPointers(first, finish) == 1 then
            local text, first_byte, end_byte = wordText(document, start, finish, node)
            local token_start = start
            local split_suffix = splitNegativeSuffix(document, start, finish, text, node, first_byte, end_byte)
            local base_text, base_finish, base_end
            -- CRE may return each side of an apostrophe as a separate word.
            -- Keep the native endpoints, but resolve the orthographic word.
            local boundary_byte = end_byte and node.text:byte(end_byte)
            local opening_quote = (boundary_byte == 39 or boundary_byte == 226)
                and first_byte and first_byte > 1
                and (node.text:sub(first_byte - 1, first_byte - 1) == "'"
                    or (first_byte > 3 and node.text:sub(first_byte - 3, first_byte - 1) == "‘"))
            while text and end_byte and scanned < MAX_WORDS_SCANNED do
                local separator_byte = node.text:byte(end_byte)
                local separator
                if separator_byte == 39 then
                    separator = "'"
                elseif separator_byte == 226 and node.text:sub(end_byte, end_byte + 2) == "’" then
                    separator = "’"
                else
                    break
                end
                local next_start = document:getNextVisibleWordStart(start)
                if not next_start then break end
                if next_start:match("^(.*)%.%d+$") ~= node.path then break end
                local end_char = finish:match("%.(%d+)$")
                local next_char = next_start:match("%.(%d+)$")
                if not end_char or tonumber(next_char) ~= tonumber(end_char) + 1 then break end
                local following = node.text:byte(end_byte + #separator)
                if not following or not ((following >= 65 and following <= 90)
                    or (following >= 97 and following <= 122)) then break end
                if not contractionSuffix(node.text, end_byte + #separator) then
                    local boundary = node.text:find("[^A-Za-z]", end_byte + #separator) or (#node.text + 1)
                    local combined_key = Words.key(node.text:sub(first_byte, boundary - 1))
                    if not self.eligible[combined_key]
                        and not (self.phrase_words and self.phrase_words[combined_key]) then break end
                    if opening_quote and node.text:sub(boundary, boundary + #separator - 1) ~= separator then break end
                end
                local next_finish = document:getNextVisibleWordEnd(next_start)
                if not next_finish or document:compareXPointers(next_start, next_finish) ~= 1 then break end
                local suffix_end = node.text:find("[^A-Za-z]", end_byte + #separator) or (#node.text + 1)
                local finish_char = next_finish:match("%.(%d+)$")
                if tonumber(finish_char) ~= tonumber(next_char) + suffix_end - end_byte - #separator then break end
                local next_text, next_byte, next_end = wordText(document, next_start, next_finish, node)
                if not next_text or next_byte ~= end_byte + #separator then break end
                base_text, base_finish, base_end = text, finish, end_byte
                text = node.text:sub(first_byte, next_end - 1)
                finish, end_byte, start = next_finish, next_end, next_start
                scanned = scanned + 1
            end
            local key = Words.key(text)
            if split_suffix or suppressed_start == token_start then key = "" end
            suppressed_start = split_suffix
            local reconstructed_end = end_byte
            local crosses_page = base_text and last and document:compareXPointers(last, finish) == 1
            local base_key = base_text and key:match("'s$") and Words.key(base_text)
            if base_key and not tokens and not self.requested[key] then
                text, finish, end_byte, key = base_text, base_finish, base_end, base_key
            end
            if crosses_page then
                if base_key and document:compareXPointers(last, base_finish) ~= 1 then
                    key, text, finish, end_byte = base_key, base_text, base_finish, base_end
                else
                    key = ""
                end
            end
            if scanned >= MAX_WORDS_SCANNED and reconstructed_end then
                local separator_size = node.text:byte(reconstructed_end) == 39 and 1
                    or (node.text:sub(reconstructed_end, reconstructed_end + 2) == "’" and 3)
                local following = separator_size and node.text:byte(reconstructed_end + separator_size)
                if following and ((following >= 65 and following <= 90)
                    or (following >= 97 and following <= 122))
                    and contractionSuffix(node.text, reconstructed_end + separator_size) then
                    local suffix_start = document:getNextVisibleWordStart(start)
                    local suffix_finish = suffix_start and document:getNextVisibleWordEnd(suffix_start)
                    local start_char = suffix_start and suffix_start:match("%.(%d+)$")
                    local finish_char = suffix_finish and suffix_finish:match("%.(%d+)$")
                    local suffix = node.text:match("([A-Za-z]+)", reconstructed_end + separator_size)
                    if suffix and suffix:lower() ~= "s" and start_char and finish_char
                        and tonumber(finish_char) - tonumber(start_char) == #suffix then key = "" end
                end
            end
            -- A page can start inside a contraction whose first part is on
            -- the preceding page. Never resolve the remaining fragment alone.
            local continuation
            if first_visible and first_byte and first_byte > 2 then
                if node.text:sub(first_byte - 1, first_byte - 1) == "'" then
                    continuation = node.text:sub(first_byte - 2, first_byte - 2):match("[%w_]")
                elseif first_byte > 4 and node.text:sub(first_byte - 3, first_byte - 1) == "’" then
                    continuation = node.text:sub(first_byte - 4, first_byte - 4):match("[%w_]")
                end
            end
            if continuation and contraction_suffixes[key] then key = "" end
            first_visible = false
            if tokens then
                local previous = tokens[#tokens]
                -- The word scanner can step over punctuation and into another paragraph.
                -- A phrase can extend only through whitespace in its text node.
                local joined = previous and previous.end_byte and first_byte and node.path == previous.path
                    and previous.end_byte < first_byte
                    and Words.clean(node.text:sub(previous.end_byte, first_byte - 1)) == ""
                tokens[#tokens + 1] = {
                    key = key, text = text, start = token_start, finish = finish, order = order,
                    path = node.path, node_text = node.text,
                    first_byte = first_byte, end_byte = end_byte, joined = joined,
                    base_key = (key ~= "" or (crosses_page and base_finish
                        and document:compareXPointers(last, base_finish) ~= 1)) and base_key or nil,
                    base_text = base_text,
                    base_finish = base_finish, base_end = base_end,
                }
            else
                addCandidate(key, text, token_start, finish, order)
            end
        end
        local next_start = document:getNextVisibleWordStart(start)
        if not next_start or document:compareXPointers(start, next_start) ~= 1 then break end
        start = next_start
    end
    if tokens then
        local index = 1
        while index <= #tokens do
            local token = tokens[index]
            local key, end_index, base_ending = longestPhrase(self.phrases, tokens, index)
            if key then
                local ending = tokens[end_index]
                local ending_byte = base_ending and ending.base_end or ending.end_byte
                local ending_finish = base_ending and ending.base_finish or ending.finish
                local text = token.node_text:sub(token.first_byte, ending_byte - 1)
                addCandidate(key, text, token.start, ending_finish, token.order, true)
            else
                local key, text, finish = token.key, token.text, token.finish
                if key ~= "" and token.base_key and not self.requested[key] then
                    key, text, finish = token.base_key, token.base_text, token.base_finish
                end
                addCandidate(key, text, token.start, finish, token.order)
            end
            index = (end_index or index) + 1
        end
    end
    return manual, automatic, { scanned = scanned }
end

local function brightness(buffer, x, y)
    return buffer:getPixel(x, y):getColor8().a
end

local function blank(buffer, x, y, w, h, background, budget)
    if x < 0 or y < 0 or x + w > buffer:getWidth() or y + h > buffer:getHeight() then return false end
    for row = y, y + h - 1 do
        if budget then
            if budget.left < w then return nil end
            budget.left = budget.left - w
        end
        for column = x, x + w - 1 do
            if brightness(buffer, column, row) ~= background then return false end
        end
    end
    return true
end

local function inkEdge(buffer, box, background, budget, from_bottom)
    -- Word boxes describe selections and can include vertical leading.
    local first, last = box.y, box.y + box.h - 1
    if from_bottom then first, last = last, first end
    for y = first, last, from_bottom and -1 or 1 do
        local clear = blank(buffer, box.x, y, box.w, 1, background, budget)
        if clear == nil then return end
        if not clear then return y end
    end
end

local function measureHint(face, text)
    if Util.fixUtf8(text, "") ~= text then return end
    local pen, left, right, top, bottom = 0, 0, 0, 0, 0
    local previous
    for char in text:gmatch(Util.UTF8_CHAR_PATTERN) do
        local code = Utf8.utf8charcode(char)
        -- KOReader can load fallback font files during glyph lookup. Hints use the
        -- preloaded face and keep the configured mark when a glyph is unavailable.
        if not code or code < 32 or not face.ftsize:hasGlyph(code) then return end
        local glyph = RenderText:getGlyph(face, code)
        if previous then pen = pen + face.ftsize:getKerning(previous, code) end
        left = math.min(left, pen + glyph.l)
        right = math.max(right, pen + glyph.l + glyph.bb:getWidth())
        top = math.max(top, glyph.t)
        bottom = math.max(bottom, glyph.bb:getHeight() - glyph.t)
        pen = pen + glyph.ax
        previous = code
    end
    return { left = left, top = top, w = right - left, h = top + bottom }
end

local function overlaps(a, b)
    return a.x < b.x + b.w and b.x < a.x + a.w
        and a.y < b.y + b.h and b.y < a.y + a.h
end

local function clearOf(box, obstacles)
    for _, other in ipairs(obstacles) do
        if overlaps(box, other) then return false end
    end
    return true
end

function Overlay:placeHint(mark, source, limits, obstacles, budget)
    if not mark.hint_text or mark.hint_text == "" then return end
    local anchor = mark.boxes[1]
    -- Sample the page behind the word so a dark-mode page can still carry a
    -- light hint and underline.
    local background = brightness(source, 0, anchor.y + math.floor(anchor.h / 2))
    local pad = self.thickness
    local neighbor_gap = NEIGHBOR_GAP * pad
    local max_width = math.min(limits.width / 2, anchor.w + anchor.h * 6)
    local measurements = {}
    local function attempt(above)
        -- The selection box below the word includes any lookup underline.
        local edge = anchor.y + anchor.h
        if above then edge = inkEdge(source, anchor, background, budget) end
        if not edge then return end
        for index, face in ipairs(self.faces) do
            if face.size <= anchor.h * 0.75 then
                if measurements[index] == nil then
                    local size = measureHint(face, mark.hint_text)
                    -- Try a smaller face for a complete gloss before dropping it.
                    measurements[index] = size and size.w > 0 and size.w <= max_width and size or false
                end
                local size = measurements[index]
                if size and size.h > 0 then
                    local depth = self.hint_caret and math.max(0, math.min(3 * pad, math.floor((size.w - pad) / 2)))
                    local centered = math.floor(anchor.x + (anchor.w - size.w) / 2)
                    local x = math.max(pad, math.min(centered, limits.width - size.w - pad))
                    local height = size.h + 2 * pad + (depth and pad + depth or 0)
                    local start = above and edge - self.hint_gap - height or edge + self.hint_gap
                    for shift = 0, math.floor(face.size / 3) do
                        local top = start + (above and -shift or shift)
                        local rect = { x = x - pad, y = top, w = size.w + 2 * pad, h = height }
                        -- A complete gloss also needs breathing room on the
                        -- side facing the neighboring line.
                        local clear_top = top - (above and neighbor_gap or self.hint_gap)
                        local clear_height = height + neighbor_gap + self.hint_gap
                        if clear_top < limits.top or clear_top + clear_height > limits.bottom then break end
                        if clearOf({ x = rect.x, y = clear_top, w = rect.w, h = clear_height }, obstacles) then
                            local clear = blank(source, rect.x, clear_top, rect.w, clear_height, background, budget)
                            if clear == nil then return end
                            if clear then
                                obstacles[#obstacles + 1] = rect
                                local text_top = top + (not above and depth and depth + 2 * pad or pad)
                                local hint = {
                                    rect = rect, face = face, background = background,
                                    pen_x = x - size.left, baseline = text_top + size.top,
                                }
                                if depth then
                                    local word_center = math.floor(anchor.x + (anchor.w - pad) / 2)
                                    hint.guide_center = math.max(x + depth,
                                        math.min(word_center, x + size.w - depth - pad))
                                    hint.guide_y = above and text_top + size.h + pad or top + depth
                                    hint.guide_depth = depth
                                    hint.above = above
                                end
                                return hint
                            end
                        end
                    end
                end
            end
        end
    end

    local saved_budget = budget and budget.left
    local result = attempt(self.hint_position == "above")
    if not result and mark.auto then
        -- Automatic hints may use the other side of the word when the
        -- reader's preferred side is occupied by the adjacent line.
        if budget then budget.left = saved_budget end
        result = attempt(self.hint_position ~= "above")
    end
    return result
end

local function underlineBox(box, thickness, source, bottom, budget)
    local line = math.min(box.h, thickness)
    local y = box.y + box.h - line
    if source then
        local background = brightness(source, 0, box.y + math.floor(box.h / 2))
        local ink_bottom = inkEdge(source, box, background, budget, true)
        if not ink_bottom then return end
        y = math.min(ink_bottom + 2 * line, bottom - line)
        if y <= ink_bottom or not blank(source, box.x, y, box.w, line, background, budget) then return end
    end
    return { x = box.x, y = y, w = box.w, h = line }
end

local function autoLess(a, b)
    local left, right = a.auto, b.auto
    -- A model score ranks automatic candidates only when both records carry
    -- one. Equal scores keep the old band, specialist, then token order.
    if left.score ~= nil and right.score ~= nil and left.score ~= right.score then
        return left.score > right.score
    end
    if left.band ~= right.band then return left.band > right.band end
    if left.specialist ~= right.specialist then return left.specialist > right.specialist end
    return (a.order or 0) < (b.order or 0)
end

local function sameVisualLine(a, b)
    local left = a.boxes and a.boxes[1]
    local right = b.boxes and b.boxes[1]
    return left and right and math.abs(left.y - right.y) < 2
end

local function autoAllowed(mark, selected, line_limit)
    local line_count = 0
    for _, other in ipairs(selected) do
        if sameVisualLine(mark, other) then
            line_count = line_count + 1
            -- Cross-line candidates are adjacent in token order but do not
            -- compete for the same visual space. Leave those collisions to
            -- placeHint's obstacle and ink checks.
            if math.abs((mark.order or 0) - (other.order or 0)) < 8 then
                return false, "spacing"
            end
        end
    end
    if line_count >= line_limit then return false, "line_density" end
    return true
end

function Overlay:pageMarks(source, width, height, hint_bottom)
    local document = self.document
    if self.view.view_mode ~= "page" or document:getVisiblePageCount() ~= 1 then return end
    local number = document:getCurrentPage(true)
    local current_pos = document:getCurrentPos()
    local line_spacing = document.configurable and document.configurable.line_spacing
    local selection = self.reader_highlight and self.reader_highlight.hold_pos
    local cached = self.page
    if cached and cached.number == number and cached.pos == current_pos
        and cached.width == width and cached.height == height and cached.hint_bottom == hint_bottom
        and cached.line_spacing == line_spacing and cached.selection == selection then
        return cached.marks
    end
    -- The Lua wrapper cannot forward CRE's internal-page flag. Only books with
    -- hidden flows need it to keep the bookmarks and page count in the same order.
    local function pageStart(page)
        if document.hide_nonlinear_flows then return document._document:getPageXPointer(page, true) end
        return document:getPageXPointer(page)
    end
    local first = pageStart(number)
    if not first or first == "" then return end
    local last
    if number < document:getPageCount(true) then
        last = pageStart(number + 1)
        if not last or last == "" or document:compareXPointers(first, last) ~= 1 then return end
    end
    local manual, automatic, scan_stats = self:scan(first, last, width, hint_bottom)
    local auto_stats = {
        scanned = scan_stats.scanned, eligible = #automatic,
        selected = 0, misses = {},
    }
    local function miss(mark, reason)
        auto_stats.misses[#auto_stats.misses + 1] = {
            key = mark.key, canonical = mark.auto and mark.auto.canonical,
            band = mark.auto and mark.auto.band,
            specialist = mark.auto and mark.auto.specialist,
            score = mark.auto and mark.auto.score,
            order = mark.order, reason = reason,
        }
    end
    local obstacles = {}
    local budget = { left = MAX_LAYOUT_PIXELS }
    if self.style and self.style ~= "gray" then
        for _, mark in ipairs(manual) do
            for _, box in ipairs(mark.boxes) do
                box.underline = underlineBox(box, self.thickness, source, hint_bottom, budget)
                if box.underline then obstacles[#obstacles + 1] = box.underline end
            end
        end
    end
    if self.hint_position and source and self.faces[1] then
        local limits = { width = width, top = document:getHeaderHeight(), bottom = hint_bottom }
        for _, mark in ipairs(manual) do
            mark.hint = self:placeHint(mark, source, limits, obstacles, budget)
        end
        table.sort(automatic, autoLess)
        local selected = {}
        local geometry_count = 0
        local line_limit = self.auto and self.auto.line_density or 2
        for index, mark in ipairs(automatic) do
            if geometry_count >= MAX_MARKED_WORDS or budget.left <= 0 then
                for rest = index, #automatic do miss(automatic[rest], "geometry_budget") end
                break
            end
            local hint = self.auto.hint(mark.key, mark.auto.canonical, mark.text)
            hint = hint and Words.clean(hint) or nil
            if not hint or hint == "" or #hint > MAX_HINT_BYTES
                or hint:find("%.%.%.$") or hint:find("…$") then
                miss(mark, "no_gloss")
            else
                mark.hint_text = hint
                local boxes = {}
                local original = document:getScreenBoxesFromPositions(mark.pos0, mark.pos1, true)
                for _, box in ipairs(original) do
                    local on_screen = clip(box, width, height)
                    if on_screen then boxes[#boxes + 1] = on_screen end
                end
                if #boxes == 0 then
                    miss(mark, "no_geometry")
                else
                    geometry_count = geometry_count + 1
                    mark.boxes = boxes
                    local allowed, reason = autoAllowed(mark, selected, line_limit)
                    if not allowed then
                        miss(mark, reason)
                    else
                        local placed = self:placeHint(mark, source, limits, obstacles, budget)
                        if placed then
                            mark.hint = placed
                            selected[#selected + 1] = mark
                        else
                            miss(mark, "fit")
                        end
                    end
                end
            end
        end
        auto_stats.selected = #selected
        for _, mark in ipairs(selected) do manual[#manual + 1] = mark end
    end
    local marks = manual
    self.page = {
        number = number, pos = current_pos, width = width, height = height,
        hint_bottom = hint_bottom, line_spacing = line_spacing, selection = selection,
        marks = marks, stats = auto_stats,
    }
    return marks
end

function Overlay:paintMark(buffer, x, y, box, ink, dark)
    if self.style == "gray" then
        if dark then
            buffer:lightenRect(x + box.x, y + box.y, box.w, box.h, 0.15)
        else
            buffer:darkenRect(x + box.x, y + box.y, box.w, box.h, 0.15)
        end
    elseif box.underline then
        local line = box.underline
        if self.style == "dotted" then
            for offset = 0, line.w - 1, line.h * 3 do
                buffer:paintRect(x + line.x + offset, y + line.y, math.min(line.h, line.w - offset), line.h, ink)
            end
        else
            buffer:paintRect(x + line.x, y + line.y, line.w, line.h, ink)
        end
    end
end

local function offsetBox(box, x, y)
    return { x = x + box.x, y = y + box.y, w = box.w, h = box.h }
end

local function paintHintGuide(buffer, x, y, hint, pad, ink)
    local left = x + hint.rect.x + pad
    local right = x + hint.rect.x + hint.rect.w - pad
    local center = x + hint.guide_center
    local rail = y + hint.guide_y
    local depth = hint.guide_depth
    local direction = hint.above and 1 or -1
    if center - depth > left then
        buffer:paintRect(left, rail, center - depth - left, pad, ink)
    end
    if center + depth + pad < right then
        buffer:paintRect(center + depth + pad, rail, right - center - depth - pad, pad, ink)
    end
    for distance = depth, 1, -pad do
        local row = rail + direction * (depth - distance)
        buffer:paintRect(center - distance, row, pad, pad, ink)
        buffer:paintRect(center + distance, row, pad, pad, ink)
    end
    buffer:paintRect(center, rail + direction * depth, pad, pad, ink)
end

function Overlay:paint(buffer, x, y)
    -- ReaderView paints the original CRE buffer at this same offset.
    local offset = self.view.state.offset
    x, y = math.floor(x + offset.x), math.floor(y + offset.y)
    local source = self.document.buffer
    local area = self.view.visible_area
    local width, height = area.w, area.h
    if source then width, height = source:getWidth(), source:getHeight() end
    local hint_bottom = height
    if self.view.footer_visible then
        hint_bottom = math.min(height, math.floor(self.view.dimen.h - offset.y - self.view.footer:getHeight()))
    end
    local marks = self:pageMarks(source, width, height, hint_bottom)
    local rendered = {}
    for _, mark in ipairs(marks or {}) do
        local hint = mark.hint
        local hint_box = hint and offsetBox(hint.rect, x, y)
        -- ReaderView can draw UI indicators and saved highlights after the book.
        -- Recheck the live buffer so an otherwise valid hint won't cover them.
        if hint_box and not blank(buffer, hint_box.x, hint_box.y, hint_box.w, hint_box.h, hint.background) then
            hint_box = nil
        end
        if (not mark.auto and self.style) or hint_box then
            local anchor = mark.boxes[1]
            local background = hint and hint.background
            if not background and source and anchor then
                background = brightness(source, 0, anchor.y + math.floor(anchor.h / 2))
            end
            background = background or 255
            local dark = background < 128
            local ink = dark and Blitbuffer.COLOR_WHITE or self.color
            local boxes = {}
            for _, box in ipairs(mark.boxes) do
                if self.style and not mark.auto then
                    self:paintMark(buffer, x, y, box, ink, dark)
                end
                boxes[#boxes + 1] = offsetBox(box, x, y)
            end
            if hint_box then
                RenderText:renderUtf8Text(buffer, x + hint.pen_x, y + hint.baseline,
                    hint.face, mark.hint_text, true, false, ink)
                if hint.guide_depth then paintHintGuide(buffer, x, y, hint, self.thickness, ink) end
            end
            rendered[#rendered + 1] = {
                hint_box = hint_box, auto = mark.auto and true or false,
                hint_text = mark.hint_text,
                band = mark.auto and mark.auto.band,
                canonical = mark.auto and mark.auto.canonical,
                word = { key = mark.key, text = mark.text, pos0 = mark.pos0, pos1 = mark.pos1, boxes = boxes },
            }
        end
    end
    self.rendered = rendered
end

function Overlay:paintTo(buffer, x, y)
    self.rendered = nil
    if not self.enabled or self.failed or (not self.style and not self.hint_position) then return end
    local auto = self.auto and self.hint_position
    if not next(self.eligible) and not auto then return end
    local ok, err = pcall(self.paint, self, buffer, x, y)
    if not ok then
        self.failed = true
        self:resetLayout()
        self.on_error(err)
    end
end

local function contains(box, x, y)
    return x >= box.x and x < box.x + box.w and y >= box.y and y < box.y + box.h
end

function Overlay:hit(x, y)
    if not self.rendered then return end
    -- A hint can sit in the leading included in a word's selection box.
    for _, item in ipairs(self.rendered) do
        if item.hint_box and contains(item.hint_box, x, y) then return item.word end
    end
    for _, item in ipairs(self.rendered) do
        if not item.auto then
            for _, box in ipairs(item.word.boxes) do
                if contains(box, x, y) then return item.word end
            end
        end
    end
end

return Overlay
