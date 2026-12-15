local old_path = package.path
package.path = "./lexiread.koplugin/?.lua;" .. old_path
local saved_modules = {}
local mocked_modules = { "ffi/util", "ui/font", "ui/rendertext", "util", "lexiread/overlay" }
for name_index, name in ipairs(mocked_modules) do saved_modules[name] = package.loaded[name] end
package.loaded["lexiread/overlay"] = nil

local font_loads = 0
package.loaded["ui/font"] = {
    getFace = function(_, name, size)
        font_loads = font_loads + 1
        return {
            name = name, size = size,
            ftsize = {
                hasGlyph = function(_, code) return code < 128 end,
                getKerning = function() return 0 end,
            },
        }
    end,
}
package.loaded["ffi/util"] = { utf8charcode = string.byte }
package.loaded["util"] = {
    UTF8_CHAR_PATTERN = "[%z\1-\127\194-\253][\128-\191]*",
    fixUtf8 = function(text) return text end,
}
package.loaded["ui/rendertext"] = {
    getGlyph = function(_, face)
        local width, height = math.floor(face.size / 2), math.floor(face.size * 0.6)
        return {
            ax = width, l = 0, t = height - 1,
            bb = { getWidth = function() return width end, getHeight = function() return height end },
        }
    end,
    renderUtf8Text = function(self, buffer, x, baseline, face, text, _aligned, _justified, color)
        local glyph = self:getGlyph(face)
        local rect = { x = x, y = baseline - glyph.t, w = #text * glyph.ax, h = glyph.bb:getHeight() }
        rect.text = text
        rect.color = color
        rect.face = face
        buffer.hints[#buffer.hints + 1] = rect
        buffer:paintRect(rect.x, rect.y, rect.w, rect.h, color)
    end,
}

local Overlay = require("lexiread/overlay")
for name_index, name in ipairs(mocked_modules) do package.loaded[name] = saved_modules[name] end
package.path = old_path

local start_word = "/body/p/text().2"
local end_word = "/body/p/text().7"
local next_page = "/body/p/text().10"

local function makeBuffer(width, height)
    local rows = {}
    local colors = {}
    return {
        hints = {}, rectangles = {},
        getWidth = function() return width end,
        getHeight = function() return height end,
        getPixel = function(_, x, y)
            assert(x >= 0 and y >= 0 and x < width and y < height)
            local value = rows[y] and rows[y][x] or 255
            if not colors[value] then colors[value] = { getColor8 = function() return { a = value } end } end
            return colors[value]
        end,
        paintRect = function(self, x, y, w, h, color)
            self.rectangles[#self.rectangles + 1] = { x = x, y = y, w = w, h = h }
            for row = y, y + h - 1 do
                rows[row] = rows[row] or {}
                for column = x, x + w - 1 do rows[row][column] = color end
            end
        end,
    }
end

local function fixture()
    local box = { x = 38, y = 36, w = 36, h = 24 }
    local source = makeBuffer(150, 110)
    source:paintRect(39, 41, 34, 12, 0)
    local doc = {
        buffer = source, page = 1, visible_pages = 1, scans = 0,
        getCurrentPos = function(self) return self.page * 90 end,
        getCurrentPage = function(self, internal) assert(internal) return self.page end,
        getPageCount = function(_, internal) assert(internal) return 2 end,
        getPageXPointer = function(_, number) return number == 1 and start_word or next_page end,
        getHeaderHeight = function() return 0 end,
        getVisiblePageCount = function(self) return self.visible_pages end,
        getPrevVisibleWordStart = function() return nil end,
        getNextVisibleWordStart = function() return nil end,
        getNextVisibleWordEnd = function(_, start)
            return start == start_word and end_word or "/body/p/text().15"
        end,
        compareXPointers = function(_, a, b)
            local first, last = tonumber(a:match("%.(%d+)$")), tonumber(b:match("%.(%d+)$"))
            if first == last then return 0 end
            return first < last and 1 or -1
        end,
        getTextFromXPointers = function()
            error("Painting must preserve native selections")
        end,
        getTextFromXPointer = function(self)
            self.scans = self.scans + 1
            return "À Haven   other"
        end,
        getScreenBoxesFromPositions = function(_, start, finish, segments)
            assert(start == start_word and finish == end_word and segments)
            return { box }
        end,
    }
    local overlay = Overlay.new(doc, 0, 1, error)
    overlay.view = {
        view_mode = "page",
        state = { offset = { x = 4, y = 8 } },
        visible_area = { w = 150, h = 110 },
        dimen = { w = 166, h = 129 },
    }
    return overlay, doc, box
end

local function destination()
    local buffer = makeBuffer(178, 146)
    -- The book is painted at ReaderView's offset plus the parent origin (3, 2).
    buffer:paintRect(46, 51, 34, 12, 0)
    return buffer
end

do
    local overlay, doc = fixture()
    overlay:configure(true, nil, { haven = "refuge" }, "above")
    local loaded = font_loads
    local bb = destination()
    assert(overlay:hit(52, 55) == nil, "The word is clickable only after a paint")
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "The definition should fit above the word")
    assert(51 - (hint.y + hint.h) >= 5, "Leave space for the guide between hint and word")
    local word = assert(overlay:hit(hint.x, hint.y))
    assert(word == overlay:hit(52, 55), "Tapping the hint or word returns the same occurrence")
    assert(word.key == "haven" and word.text == "Haven" and word.pos0 == start_word and word.pos1 == end_word)
    assert(word.boxes[1].x == 45 and word.boxes[1].y == 46, "Selection boxes are in screen coordinates")
    assert(overlay:hit(10, 10) == nil)
    local tip = bb.rectangles[#bb.rectangles]
    assert(tip.x == 62 and tip.y == 49, "The guide should point toward the center of the word")
    assert(font_loads == loaded, "Painting should not load font files")

    local repainted = destination()
    overlay:paintTo(repainted, 3, 2)
    assert(#repainted.hints == 1 and doc.scans == 1, "Repaints reuse page geometry")
    local obstructed = destination()
    obstructed:paintRect(hint.x, hint.y, hint.w, hint.h, 80)
    overlay:paintTo(obstructed, 3, 2)
    assert(#obstructed.hints == 0 and overlay:hit(52, 55) == nil,
        "A new UI element should prevent the cached hint and its tap target")
    overlay:resetLayout()
    assert(overlay:hit(hint.x, hint.y) == nil)
    overlay:paintTo(destination(), 3, 2)
    assert(doc.scans == 2)
    doc.configurable = { line_spacing = 175 }
    overlay:paintTo(destination(), 3, 2)
    assert(doc.scans == 3, "Changing KOReader line spacing invalidates cached hint positions")
    overlay.reader_highlight = { hold_pos = {} }
    overlay:paintTo(destination(), 3, 2)
    overlay.reader_highlight.hold_pos = nil
    overlay:paintTo(destination(), 3, 2)
    assert(doc.scans == 5, "Clearing the dictionary selection recalculates hint positions")
    doc.page = 2
    local turned = destination()
    overlay:paintTo(turned, 3, 2)
    assert(#turned.hints == 0 and overlay:hit(52, 55) == nil, "Page turns must discard old hints")
end

do
    local overlay = fixture()
    local function tipAt(spacing, side)
        overlay:configure(true, nil, { haven = "refuge" }, side, nil, spacing)
        local bb = destination()
        overlay:paintTo(bb, 3, 2)
        assert(bb.hints[1])
        return bb.rectangles[#bb.rectangles].y, bb.hints[1]
    end
    assert(tipAt(1, "above") - tipAt(6, "above") == 5)
    assert(tipAt(6, "below") - tipAt(1, "below") == 5)
    local tip, label = tipAt(3, "below")
    assert(tip < label.y, "A guide below the word must point upward")
end

for _, side in ipairs({ "above", "below" }) do
    local overlay, doc = fixture()
    local neighbor_y = side == "above" and 19 or 76
    doc.buffer:paintRect(0, neighbor_y, 150, 6, 0)
    overlay:configure(true, "solid", { haven = "refuge" }, side, nil, 1)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0, "Reject a hint that would crowd the neighboring " .. side .. " line")
    assert(overlay:hit(52, 55).key == "haven", "Keep the lookup mark when the gloss has no room")
end

do
    local overlay = fixture()
    overlay:configure(true, nil, { haven = "refuge" }, "below")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1])
    assert(hint.y > 63, "Below mode must keep the hint below the word")
    assert(overlay:hit(hint.x, hint.y).key == "haven")

    overlay.view.footer_visible = true
    overlay.view.footer = { getHeight = function() return 62 end }
    bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and overlay:hit(52, 55) == nil, "Do not place hints under a visible footer")
end

do
    local overlay = fixture()
    overlay:configure(true, "solid", { haven = "refuge" }, "below")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local underline = bb.rectangles[2]
    assert(underline.y == 64, "Underline follows the lowest visible glyph instead of selection leading")
    local hint = assert(bb.hints[1], "A below hint must clear the underline")
    assert(hint.y > 69, "The below hint must start under the selection box")
    assert(overlay:hit(hint.x, hint.y).key == "haven")
end

do
    local overlay, document = fixture()
    document.buffer:paintRect(52, 53, 2, 3, 0)
    overlay:configure(true, "dotted", { haven = true })
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(bb.rectangles[2].y == 67, "Dotted marks clear descending glyphs")
end

do
    local overlay, doc = fixture()
    doc.buffer:paintRect(19, 20, 74, 21, 0) -- another line with long descenders
    overlay:configure(true, "solid", { haven = "refuge" }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and #bb.rectangles == 2, "Paint the configured mark when the hint is crowded")
    assert(overlay:hit(52, 55).key == "haven")

    overlay:configure(true, nil, { haven = true }, "above")
    bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and overlay:hit(52, 55) == nil, "Unavailable definitions are not tappable in hint-only mode")
end

do
    local overlay, doc = fixture()
    overlay:configure(true, "dotted", { haven = true }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.rectangles > 2 and #bb.hints == 0, "Dotted marks work without a definition")
    assert(overlay:hit(52, 55).key == "haven")
    overlay.view.view_mode = "scroll"
    bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.rectangles == 1 and overlay:hit(52, 55) == nil, "Scroll mode should leave the page alone")
    overlay.view.view_mode = "page"
    doc.visible_pages = 2
    overlay:paintTo(bb, 3, 2)
    assert(#bb.rectangles == 1 and overlay:hit(52, 55) == nil, "Two-page mode should leave the page alone")
end

do
    local overlay = fixture()
    overlay:configure(true, nil, { haven = "a refuge" }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(bb.hints[1].w == 64, "Use the largest hint font that fits")
end

for _, side in ipairs({ "above", "below" }) do
    local overlay = fixture()
    overlay:configure(true, nil, { haven = "refuge" }, side, nil, 1,
        { face = "smallinfont", size = 12, style = "plain" })
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "Plain hints should render on the chosen side")
    assert(hint.face.name == "smallinfont" and hint.face.size == 12,
        "Use the selected font and nominal font size when it fits")
    assert(#bb.rectangles == 2, "Plain hints paint the gloss without a caret")
    if side == "above" then
        assert(hint.y + hint.h < 51)
    else
        assert(hint.y > 69)
    end
    assert(overlay:hit(hint.x, hint.y).key == "haven", "Plain hints remain tappable")

    local obstructed = destination()
    obstructed:paintRect(hint.x, hint.y, hint.w, hint.h, 80)
    overlay:paintTo(obstructed, 3, 2)
    assert(#obstructed.hints == 0 and overlay:hit(hint.x, hint.y) == nil,
        "Plain hints also give way to page overlays")
end

do
    local overlay = fixture()
    overlay:configure(true, nil, { haven = "a refuge" }, "above", nil, 1,
        { face = "smallinfofontbold", size = 20, style = "caret" })
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "A large preferred size should fall back to a font that fits")
    assert(hint.face.name == "smallinfofontbold" and hint.face.size == 18,
        "The smaller hint keeps the selected font")
    assert(#bb.rectangles > 2, "The caret remains visible with another font and size")
end

do
    local Blitbuffer = require("ffi/blitbuffer")
    local overlay, doc = fixture()
    local source = makeBuffer(150, 110)
    source:paintRect(0, 0, 150, 110, 40)
    source:paintRect(39, 41, 34, 12, 255)
    doc.buffer = source
    overlay:configure(true, nil, { haven = "refuge" }, "above")
    local bb = makeBuffer(178, 146)
    bb:paintRect(0, 0, 178, 146, 40)
    bb:paintRect(46, 51, 34, 12, 255)
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "A dark page must still render the hint")
    assert(hint.color == Blitbuffer.COLOR_WHITE, "Dark-page hint ink must be light")
end

do
    local overlay = fixture()
    overlay:configure(true, nil, { haven = "a very long definition that will not fit" }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0, "A complete hint that does not fit must stay absent")
    assert(overlay:hit(52, 55) == nil, "An absent hint must not leave a tap target")

    overlay:configure(true, "solid", { haven = "a very long definition that will not fit" }, "above")
    bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and #bb.rectangles == 2, "The configured word mark must remain without a hint")
    assert(overlay:hit(52, 55).key == "haven", "A marked word stays actionable without a hint")
end

do
    local overlay = fixture()
    overlay:configure(true, "solid", { haven = "refuge" }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 1 and #bb.rectangles > 3, "Marks and inline hints can be enabled together")
end

do
    local overlay, doc = fixture()
    doc.hide_nonlinear_flows = true
    doc._document = {
        getPageXPointer = function(_, page, internal)
            assert(internal, "Hidden flows need internal page numbering")
            return page == 1 and start_word or next_page
        end,
    }
    doc.getPageXPointer = function() error("The wrapper drops the internal page flag") end
    overlay:configure(true, nil, { haven = "refuge" }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 1)
end

local function phraseFixture(texts)
    local overlay, doc = fixture()
    texts = texts or { "Right  angle triangle. First. Aid Water", "Cycle" }
    local starts, finishes = {}, {}
    local function pointer(paragraph, offset)
        return string.format("/body/p[%d]/text().%d", paragraph, offset)
    end
    local function position(xp)
        local paragraph, offset = xp:match("p%[(%d+)%]/text%(%)%.(%d+)$")
        return tonumber(paragraph), tonumber(offset)
    end
    local function characters(value)
        return #(value:gsub("[\128-\191]", ""))
    end
    for paragraph, value in ipairs(texts) do
        for first, _, finish in value:gmatch("()(%a+)()") do
            local start = pointer(paragraph, characters(value:sub(1, first - 1)))
            starts[#starts + 1] = start
            -- The native word scanner skips punctuation between words.
            finishes[start] = pointer(paragraph, characters(value:sub(1, finish - 1)))
        end
    end
    local next_word = {}
    for index = 1, #starts - 1 do next_word[starts[index]] = starts[index + 1] end
    doc.compareXPointers = function(_, a, b)
        local a_paragraph, a_offset = position(a)
        local b_paragraph, b_offset = position(b)
        if a_paragraph ~= b_paragraph then return a_paragraph < b_paragraph and 1 or -1 end
        if a_offset == b_offset then return 0 end
        return a_offset < b_offset and 1 or -1
    end
    doc.getPageXPointer = function(_, page) return page == 1 and starts[1] or pointer(2, characters(texts[2])) end
    doc.getNextVisibleWordStart = function(_, start) return next_word[start] end
    doc.getNextVisibleWordEnd = function(_, start) return finishes[start] end
    doc.getTextFromXPointer = function(_, xp) return texts[position(xp)] end
    doc.getScreenBoxesFromPositions = function(_, start, finish, segments)
        assert(start == starts[1] and (finish == finishes[starts[1]] or finish == finishes[starts[2]]
            or finish == finishes[starts[3]]) and segments,
            "Only the real phrase should request native selection geometry")
        return { { x = 38, y = 36, w = 76, h = 24 } }
    end
    return overlay, doc, starts, finishes
end

local function splitNegativeFixture(quoted, external_quote, separator_width)
    local overlay, doc = fixture()
    local left, right, tail = "/body/p/text()[1]", "/body/p/em/text()", "/body/p/text()[2]"
    local prefix = quoted and "‘green’" or external_quote and "green’" or "don’"
    local start = left .. (quoted and ".1" or ".0")
    local finish = left .. (quoted and ".6" or external_quote and ".5" or ".3")
    local suffix, suffix_end, control, control_end = right .. ".0", right .. ".1", tail .. ".1", tail .. ".2"
    local order = { [start] = 1, [finish] = 2, [left .. (quoted and ".7" or external_quote and ".6" or ".4")] = 3,
        [suffix] = 4, [suffix_end] = 5, [control] = 6, [control_end] = 7 }
    doc.compareXPointers = function(_, a, b)
        return order[a] == order[b] and 0 or (order[a] < order[b] and 1 or -1)
    end
    doc.getPrevVisibleWordStart = function() return nil end
    doc.getPrevVisibleChar = function(_, xp)
        if quoted and xp == start then return left .. ".0" end
        if external_quote and xp == start then return "/body/p/span/text().0" end
    end
    doc.getNextVisibleWordStart = function(_, xp)
        if xp == start then return suffix end
        if xp == suffix then return control end
    end
    doc.getNextVisibleWordEnd = function(_, xp)
        if xp == start then return finish end
        if xp == suffix then return suffix_end end
        if xp == control then return control_end end
    end
    doc.getNextVisibleChar = function(_, xp)
        if xp == finish then return left .. (quoted and ".7" or external_quote and ".6" or ".4") end
        return suffix
    end
    doc.getTextFromXPointer = function(_, xp)
        if external_quote and xp == "/body/p/span/text().0" then return "‘" end
        if xp:find("text%(%).*%[%d+%]") and xp:find(left, 1, true) then return prefix end
        if xp:find(right, 1, true) then return "t" end
        return " t"
    end
    doc.getScreenBoxesFromPositions = function(_, a)
        if a == start then return { {x = 10, y = 20, w = 30, h = 20} } end
        if a == finish then return { {x = 40, y = 20, w = 4, h = 20} } end
        return { {x = 44 + (separator_width or 0), y = 20, w = 10, h = 20} }
    end
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end, disabled = {},
    })
    return overlay, start
end

do
    local overlay, start = splitNegativeFixture(false)
    local _, automatic = overlay:scan(start, nil, 150, 110)
    assert(#automatic == 1 and automatic[1].key == "t",
        "Suppress the split negative contraction but keep the independent letter")
end

do
    local overlay, start = splitNegativeFixture(true)
    local _, automatic = overlay:scan(start, nil, 150, 110)
    assert(#automatic == 3 and automatic[1].key == "green" and automatic[2].key == "t",
        "A closing quotation must not suppress either word")
end

do
    local overlay, start = splitNegativeFixture(false, true)
    local _, automatic = overlay:scan(start, nil, 150, 110)
    assert(#automatic == 3 and automatic[1].key == "green" and automatic[2].key == "t",
        "An opening quotation in a preceding node must preserve both words")
end

do
    local overlay, start = splitNegativeFixture(false, false, 8)
    local _, automatic = overlay:scan(start, nil, 150, 110)
    assert(#automatic == 3 and automatic[1].key == "don" and automatic[2].key == "t",
        "An inline rendered separator must not suppress either word")
end

do
    local overlay, doc, starts = phraseFixture({ "don't we’re haven’t 'quoted' t", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "don't" and automatic[1].text == "don't",
        "A contraction must be resolved as a whole, not as don and t")
    assert(automatic[2].key == "we're" and automatic[2].text == "we’re",
        "Curly-apostrophe contractions must not produce re")
    assert(automatic[3].key == "haven't",
        "A contraction must not become a hint for its unrelated prefix")
    assert(automatic[4].key == "quoted" and automatic[5].key == "t",
        "Quoted words and standalone letters must remain independent")
end

do
    local overlay, doc, starts = phraseFixture({ "don't continue", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return key == "t" and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[2], doc:getPageXPointer(2), 150, 110)
    assert(#automatic == 0, "A page starting at the contraction suffix must not hint the letter t")
end


do
    local overlay, doc, starts = phraseFixture({ "‘don’t’ continue", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "don't" and automatic[2].key == "continue",
        "A quoted contraction must remain one word")
end

do
    local overlay, doc, starts = phraseFixture({ "‘don’t go’", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "don't" and automatic[2].key == "go",
        "A contraction within a multiword quotation must remain one word")
end

do
    local overlay, doc, starts = phraseFixture({ "‘savage’and ‘later’", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "savage" and automatic[2].key == "and"
        and automatic[3].key == "later", "Closing quotes must not merge adjacent words")
end

do
    local overlay, doc, starts = phraseFixture({ "‘very savage’and later", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "very" and automatic[2].key == "savage"
        and automatic[3].key == "and", "Multiword closing quotes must preserve adjacent words")
end

do
    local overlay, doc, starts = phraseFixture({ "‘savage’T-shirt", "end" })
    local original_end = doc.getNextVisibleWordEnd
    doc.getNextVisibleWordEnd = function(self, start)
        if start == starts[2] then return "/body/p[1]/text().14" end
        return original_end(self, start)
    end
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(automatic[1].key == "savage", "A hyphenated word after a closing quote must stay separate")
end

do
    local overlay, doc, starts = phraseFixture({ "Flannery O’Connor’s novel", "end" })
    overlay:configure(true, "solid", { ["flannery o'connor"] = "writer" }, "above")
    local manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "flannery o'connor",
        "A final possessive suffix must retain the full preceding name")
end
do
    local overlay, doc, starts = phraseFixture({ "don't continue", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return (key == "don" or key == "t") and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], starts[2], 150, 110)
    assert(#automatic == 0, "A page ending inside a contraction must not hint its prefix")
end

do
    local overlay, doc, starts = phraseFixture({ "said 'quoted' end", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return key == "quoted" and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[2], doc:getPageXPointer(2), 150, 110)
    assert(#automatic == 1 and automatic[1].key == "quoted",
        "A quote after a nonbreaking space must not suppress a real word")
end

do
    local overlay, doc, starts = phraseFixture({ "chemist's notes", "end" })
    overlay:configure(true, "solid", { chemist = "person", ["chemist's"] = "shop" },
        "above", nil, nil, nil, { chemist = true })
    local manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "chemist",
        "A requested base must beat a threshold-qualified possessive")
    overlay:configure(true, "solid", { chemist = "person", ["chemist's"] = "shop" },
        "above", nil, nil, nil, { ["chemist's"] = true })
    manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "chemist's",
        "An explicitly requested whole possessive must remain available")
end

do
    local overlay, doc, starts = phraseFixture({ "chemist's shop", "end" })
    overlay:configure(true, "solid", { ["chemist's shop"] = "pharmacy" }, "above")
    local manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "chemist's shop",
        "An explicitly requested possessive phrase must retain its full spelling")
end

do
    local overlay, doc, starts, finishes = phraseFixture({ "don't today", "end" })
    overlay:configure(true, "solid", { ["don't"] = "do not" }, "above")
    local manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "don't"
        and manual[1].pos0 == starts[1] and manual[1].pos1 == finishes[starts[2]],
        "An explicitly requested contraction must use its whole native span")
end

do
    local overlay, doc, starts = phraseFixture({ "Right angle's vertex", "end" })
    overlay:configure(true, "solid", { ["right angle"] = "corner" }, "above", {
        lookup = function(key) return key == "t" and { canonical = key } end,
        disabled = {},
    })
    local manual = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "right angle",
        "A possessive must not hide an existing manually requested phrase")
end

do
    local overlay, _, starts, finishes = phraseFixture()
    overlay:configure(true, nil, {
        ["right angle"] = "corner",
        ["right angle triangle"] = "shape",
        ["first aid"] = "care",
        ["water cycle"] = "rain",
        right = "correct",
    }, "above")
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 1 and bb.hints[1].text == "shape",
        "The longest manual phrase should show with Auto Hints off")
    local word = assert(overlay:hit(bb.hints[1].x, bb.hints[1].y))
    assert(word.key == "right angle triangle" and word.text == "Right  angle triangle")
    assert(word.pos0 == starts[1] and word.pos1 == finishes[starts[3]],
        "A tap should use the native endpoints of the entire phrase")

    overlay.eligible["right angle triangle"] = nil
    overlay:refreshPhrases()
    bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 1 and bb.hints[1].text == "corner",
        "Removing a mark should refresh the page and expose the shorter phrase")
end

do
    local overlay, doc, starts = phraseFixture()
    overlay:configure(true, "solid", { ["right angle"] = "corner" }, "above", {
        lookup = function(key) return { canonical = key } end,
    })
    local manual, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "right angle")
    assert(#automatic == 5 and automatic[1].key == "triangle" and automatic[1].order == 3,
        "A manual phrase should reserve its words while later automatic candidates keep their order")

    overlay:configure(true, "solid", { ["right angle"] = true })
    manual, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#manual == 1 and manual[1].key == "right angle" and manual[1].hint_text == nil and #automatic == 0,
        "The manual mark should remain actionable when inline hints are off")
end

do
    local overlay, _, starts, finishes = phraseFixture({ "May Day triangle. First. Aid Water", "Cycle" })
    overlay:configure(true, nil, { ["may day"] = "spring festival" }, "above")
    local manual = overlay:scan(starts[1], finishes[starts[3]], 150, 110)
    assert(#manual == 1 and manual[1].key == "may day" and manual[1].text == "May Day",
        "A requested phrase must match the page despite case-preserved token keys")
end

local autoRecord = {
    tier = 1, freq = 3, communication = 1, awl = 1, style = 0, canonical = "haven",
}
local function autoLookup(surface)
    if surface == "haven" then return autoRecord end
end

do
    local overlay = fixture()
    local calls = {}
    local auto = {
        lookup = function(key, text)
            assert(key == "haven" and text == "Haven", "Auto Hints should receive the exact page spelling")
            return autoLookup(key)
        end,
        disabled = {},
        hint = function(surface, canonical, text)
            calls[#calls + 1] = { surface = surface, canonical = canonical, text = text }
            return "refuge"
        end,
    }
    overlay:configure(true, nil, {}, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "An automatic hint must paint without manual eligibility")
    local tip = bb.rectangles[#bb.rectangles]
    assert(tip.x == 62 and tip.y == 49, "An automatic hint should point to its word")
    assert(calls[1].surface == "haven" and calls[1].canonical == "haven" and calls[1].text == "Haven")
    assert(overlay:hit(hint.x, hint.y).key == "haven")
    assert(overlay:hit(52, 55) == nil, "An automatic hint must not make the unmarked word tappable")

    local obstructed = destination()
    obstructed:paintRect(hint.x, hint.y, hint.w, hint.h, 80)
    overlay:paintTo(obstructed, 3, 2)
    assert(#obstructed.rectangles == 2, "A hidden gloss must leave no cue")
end

for _, width in ipairs({ 150, 220 }) do
    local overlay, doc = fixture()
    local word_starts, word_ends, boxes = {}, {}, {}
    local text = ""
    local function pointer(offset)
        return "/body/p/text()." .. offset
    end
    for line = 1, 6 do
        local start = pointer(#text)
        word_starts[#word_starts + 1] = start
        text = text .. "Haven"
        word_ends[start] = pointer(#text)
        boxes[start] = { x = 38, y = 36 + (line - 1) * 45, w = 36, h = 24 }
        for _ = 1, 7 do
            text = text .. " "
            start = pointer(#text)
            word_starts[#word_starts + 1] = start
            text = text .. "a"
            word_ends[start] = pointer(#text)
        end
        text = text .. " "
    end
    local next_word = {}
    for index = 1, #word_starts - 1 do
        next_word[word_starts[index]] = word_starts[index + 1]
    end
    doc.getPageXPointer = function(_, page) return page == 1 and word_starts[1] or pointer(#text) end
    doc.getTextFromXPointer = function() return text end
    doc.getNextVisibleWordEnd = function(_, start) return word_ends[start] end
    doc.getNextVisibleWordStart = function(_, start) return next_word[start] end
    doc.getScreenBoxesFromPositions = function(_, start) return { boxes[start] } end
    doc.buffer = makeBuffer(width, 300)
    local bb = makeBuffer(width, 300)
    for _, box in pairs(boxes) do
        doc.buffer:paintRect(box.x + 1, box.y + 5, box.w - 2, 12, 0)
        bb:paintRect(box.x + 5, box.y + 13, box.w - 2, 12, 0)
    end
    overlay.view.visible_area = { w = width, h = 300 }
    overlay:configure(true, nil, {}, "above", {
        lookup = autoLookup,
        hint = function() return "refuge" end,
    })
    overlay:paintTo(bb, 0, 0)
    assert(#bb.hints == 6, "Local spacing should allow every eligible occurrence with room across the page")
    assert(overlay:hit(bb.hints[6].x, bb.hints[6].y).pos0 == word_starts[41],
        "The last hint stays tappable even when the other occurrences are present")
end

do
    local overlay = fixture()
    local auto = {
        lookup = autoLookup,
        density = 3, disabled = {},
        hint = function() return "manual" end,
    }
    overlay:configure(true, nil, { haven = "manual" }, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(bb.hints[1].text == "manual", "Manual eligibility must win over an automatic hint")
end

do
    local overlay = fixture()
    local auto = {
        lookup = autoLookup,
        density = 3, disabled = { haven = true },
        hint = function() return "refuge" end,
    }
    overlay:configure(true, nil, {}, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and overlay:hit(52, 55) == nil,
        "Known/hidden automatic hints must be suppressed")
end

do
    local overlay, doc = fixture()
    -- Occupy the preferred side with page ink; an automatic hint may use the
    -- free side, while a configured manual hint stays on the chosen side.
    doc.buffer:paintRect(20, 20, 110, 15, 0)
    local auto = {
        lookup = autoLookup,
        density = 3, disabled = {},
        hint = function() return "refuge" end,
    }
    overlay:configure(true, nil, {}, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    local hint = assert(bb.hints[1], "An automatic hint must use the free side")
    assert(hint.y > 51, "The automatic hint should fall back below the word")
end

do
    local overlay = fixture()
    local auto = {
        lookup = autoLookup,
        density = 3, disabled = {},
        hint = function() return "refuge" end,
    }
    overlay:configure(true, "solid", {}, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 1)
    assert(overlay:hit(52, 55) == nil, "The guide must not make the word tappable")
end

do
    local overlay = fixture()
    local auto = {
        lookup = autoLookup,
        density = 3, disabled = {},
        hint = function() return nil end,
    }
    overlay:configure(true, nil, {}, "above", auto)
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(#bb.hints == 0 and overlay:hit(52, 55) == nil,
        "A missing short definition must skip the automatic hint")
end

print("Overlay tests passed")

-- New policy: rank by band/specialist/order before the geometry cap, scan
-- beyond 64 manually marked words, and allow two automatic hints per line.
local function denseFixture(count)
    local overlay, doc = fixture()
    local boxes, starts, ends = {}, {}, {}
    local text = ""
    local spacing = 72
    local page_width = 190
    local page_height = 40 + count * spacing + 160
    for index = 1, count do
        local start = "/body/p/text()." .. #text
        starts[index] = start
        text = text .. "w" .. index .. " "
        ends[start] = "/body/p/text()." .. (#text - 1)
        boxes[start] = { x = 30, y = 40 + (index - 1) * spacing, w = 36, h = 24 }
    end
    local next_word = {}
    for index = 1, #starts - 1 do next_word[starts[index]] = starts[index + 1] end
    doc.getPageXPointer = function(_, page) return page == 1 and starts[1] or "/body/p/text()." .. #text end
    doc.getTextFromXPointer = function() return text end
    doc.getNextVisibleWordEnd = function(_, start) return ends[start] end
    doc.getNextVisibleWordStart = function(_, start) return next_word[start] end
    doc.getScreenBoxesFromPositions = function(_, start) return { boxes[start] } end
    doc.buffer = makeBuffer(page_width, page_height)
    local bb = makeBuffer(page_width, page_height)
    for _, box in pairs(boxes) do
        doc.buffer:paintRect(box.x + 1, box.y + 5, box.w - 2, 12, 0)
        bb:paintRect(box.x + 1, box.y + 5, box.w - 2, 12, 0)
    end
    overlay.view.visible_area = { w = page_width, h = page_height }
    overlay.view.dimen = { w = page_width + 16, h = page_height + 16 }
    return overlay, doc, bb, starts
end

do
    local overlay, doc, starts = phraseFixture({ string.rep("word ", 1399) .. "savage’and", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return key == "savage" and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#automatic == 1 and automatic[1].key == "savage",
        "A closing quote at the scan cap must not suppress a complete word")
end

do
    local overlay, doc, starts = phraseFixture({ string.rep("word ", 1399) .. "don't", "end" })
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return key == "don" and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#automatic == 0, "A contraction prefix at the scan cap must not be hinted alone")
end

do
    local overlay, doc, starts = phraseFixture({ string.rep("word ", 1399) .. "savage’T-shirt", "end" })
    local original_end = doc.getNextVisibleWordEnd
    doc.getNextVisibleWordEnd = function(self, start)
        if start == starts[1401] then
            local offset = tonumber(start:match("%.(%d+)$"))
            return "/body/p[1]/text()." .. (offset + 7)
        end
        return original_end(self, start)
    end
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return key == "savage" and { canonical = key } end,
        disabled = {},
    })
    local _, automatic = overlay:scan(starts[1], doc:getPageXPointer(2), 150, 110)
    assert(#automatic == 1 and automatic[1].key == "savage",
        "A hyphenated word after a quote must remain separate at the scan cap")
end

do
    local overlay, _, bb = denseFixture(70)
    local records = {}
    for index = 1, 70 do
        records["w" .. index] = {
            canonical = "w" .. index,
            band = index == 70 and 6 or 4,
            specialist = index == 70 and 1 or 0,
        }
    end
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key) return records[key] end,
        disabled = {},
        line_density = 2,
        hint = function(surface) return "hint " .. surface end,
    })
    local manual, automatic = overlay:scan(
        overlay.document:getPageXPointer(1),
        overlay.document:getPageXPointer(2), 190, 40 + 70 * 72 + 160)
    assert(#manual == 0, "Dense fixture should exercise automatic candidates")
    assert(#automatic == 70, "Every automatic candidate must be scanned before ranking")
    assert(automatic[70].key == "w70", "The last candidate must survive the scan")
    table.sort(automatic, function(a, b)
        if a.auto.band ~= b.auto.band then return a.auto.band > b.auto.band end
        if a.auto.specialist ~= b.auto.specialist then return a.auto.specialist > b.auto.specialist end
        return a.order < b.order
    end)
    assert(automatic[1].key == "w70", "Band/specialist ranking must put w70 first")
end

do
    local overlay, doc = fixture()
    local starts, ends, boxes = {}, {}, {}
    local text = ""
    local function pointer(offset) return "/body/p/text()." .. offset end
    for line = 1, 2 do
        for index = 1, 9 do
            local start = pointer(#text)
            starts[#starts + 1] = start
            if index == 1 or index == 9 then
                text = text .. "Haven"
                ends[start] = pointer(#text)
                boxes[start] = {
                    x = index == 1 and 38 or 200,
                    y = 36 + (line - 1) * 45,
                    w = 36, h = 24,
                }
            else
                text = text .. "a"
                ends[start] = pointer(#text)
            end
            if index < 9 then text = text .. " " end
        end
        text = text .. " "
    end
    local next_word = {}
    for index = 1, #starts - 1 do next_word[starts[index]] = starts[index + 1] end
    doc.getPageXPointer = function(_, page)
        return page == 1 and starts[1] or pointer(#text)
    end
    doc.getTextFromXPointer = function() return text end
    doc.getNextVisibleWordEnd = function(_, start) return ends[start] end
    doc.getNextVisibleWordStart = function(_, start) return next_word[start] end
    doc.getScreenBoxesFromPositions = function(_, start)
        local box = boxes[start]
        return box and { box } or {}
    end
    doc.buffer = makeBuffer(320, 150)
    local bb = makeBuffer(320, 150)
    for _, box in pairs(boxes) do
        doc.buffer:paintRect(box.x + 1, box.y + 5, box.w - 2, 12, 0)
        -- Match the reader offset used by paintTo so the hint rectangles
        -- remain clear in the live destination buffer.
        bb:paintRect(box.x + 5, box.y + 13, box.w - 2, 12, 0)
    end
    overlay.view.visible_area = { w = 320, h = 150 }
    local records = {
        haven = { canonical = "haven", band = 6, specialist = 0 },
    }
    local auto = {
        lookup = function(key) return records[key] end,
        disabled = {},
        line_density = 2,
        hint = function() return "refuge" end,
    }
    overlay:configure(true, nil, {}, "above", auto)
    overlay:paintTo(bb, 0, 0)
    local per_line = {}
    for _, item in ipairs(overlay.rendered) do
        if item.auto and item.hint_box then
            local y = item.word.boxes[1].y
            per_line[y] = (per_line[y] or 0) + 1
        end
    end
    local total = 0
    for _, count in pairs(per_line) do
        assert(count == 2, "Default density must paint two hints on each eligible line")
        total = total + count
    end
    assert(total == 4, "Two lines must each exercise the two-hint default")

    auto.line_density = 1
    overlay:configure(true, nil, {}, "above", auto)
    bb = makeBuffer(320, 150)
    overlay:paintTo(bb, 0, 0)
    per_line = {}
    for _, item in ipairs(overlay.rendered) do
        if item.auto and item.hint_box then
            local y = item.word.boxes[1].y
            per_line[y] = (per_line[y] or 0) + 1
        end
    end
    total = 0
    for _, count in pairs(per_line) do
        assert(count == 1, "One hint per line setting must be honored")
        total = total + count
    end
    assert(total == 2, "Two lines must each exercise the one-hint setting")

    auto.line_density = 1
end

do
    local overlay, doc = fixture()
    local calls = 0
    local records = { haven = { canonical = "haven", band = 6, specialist = 0 } }
    overlay:configure(true, nil, {}, "above", {
        lookup = function(key)
            calls = calls + 1
            return records[key]
        end,
        disabled = {},
        line_density = 2,
        hint = function() return "refuge" end,
    })
    local bb = destination()
    overlay:paintTo(bb, 3, 2)
    assert(calls > 0, "A cold page must resolve automatic candidates")
    assert(doc.scans > 0, "A cold page must scan page words")
    local cold_calls, cold_scans = calls, doc.scans
    overlay:paintTo(bb, 3, 2)
    assert(calls == cold_calls, "A warm page cache must not resolve labels again")
    assert(doc.scans == cold_scans, "A warm page cache must not scan page words again")
end


do
    -- A model score reorders automatic candidates; equal scores keep the old
    -- band, specialist, and token order.
    local function renderOrder(records)
        local overlay, doc = denseFixture(2)
        overlay:configure(true, nil, {}, "above", {
            lookup = function(key) return records[key] end,
            disabled = {},
            line_density = 2,
            hint = function(surface) return "hint " .. surface end,
        })
        local buffer = makeBuffer(190, 40 + 2 * 72 + 160)
        overlay:paintTo(buffer, 0, 0)
        local order = {}
        for _, item in ipairs(overlay.rendered or {}) do
            if item.auto then order[#order + 1] = item.word.key end
        end
        return order
    end
    local higher = {
        w1 = { canonical = "w1", band = 4, specialist = 0, score = 0.95 },
        w2 = { canonical = "w2", band = 6, specialist = 0, score = 0.20 },
    }
    local order = renderOrder(higher)
    assert(#order == 2 and order[1] == "w1" and order[2] == "w2",
        "A higher model score must rank before the old band order")
    local tied = {
        w1 = { canonical = "w1", band = 4, specialist = 0, score = 0.50 },
        w2 = { canonical = "w2", band = 6, specialist = 0, score = 0.50 },
    }
    order = renderOrder(tied)
    assert(#order == 2 and order[1] == "w2" and order[2] == "w1",
        "Equal model scores must keep the old band order")
end
