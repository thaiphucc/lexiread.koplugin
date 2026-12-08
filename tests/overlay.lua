local old_path = package.path
package.path = "./lexiread.koplugin/?.lua;" .. old_path
local saved_modules = {}
local mocked_modules = { "ffi/util", "ui/font", "ui/rendertext", "util", "lexiread/overlay" }
for name_index, name in ipairs(mocked_modules) do saved_modules[name] = package.loaded[name] end
package.loaded["lexiread/overlay"] = nil

local font_loads = 0
package.loaded["ui/font"] = {
    getFace = function(_, _, size)
        font_loads = font_loads + 1
        return {
            size = size,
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
    assert(hint.y + hint.h < 51, "The hint must clear the word's ink")
    local word = assert(overlay:hit(hint.x, hint.y))
    assert(word == overlay:hit(52, 55), "Tapping the hint or word returns the same occurrence")
    assert(word.key == "haven" and word.text == "Haven" and word.pos0 == start_word and word.pos1 == end_word)
    assert(word.boxes[1].x == 45 and word.boxes[1].y == 46, "Selection boxes are in screen coordinates")
    assert(overlay:hit(10, 10) == nil)
    assert(#bb.rectangles == 2, "Hint-only mode should not paint a mark")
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
    doc.page = 2
    local turned = destination()
    overlay:paintTo(turned, 3, 2)
    assert(#turned.hints == 0 and overlay:hit(52, 55) == nil, "Page turns must discard old hints")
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
    local hint = assert(bb.hints[1], "A below hint must clear the underline")
    assert(hint.y > 69, "The below hint must start under the selection box")
    assert(overlay:hit(hint.x, hint.y).key == "haven")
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
    assert(#bb.hints == 1 and #bb.rectangles == 3, "Marks and inline hints can be enabled together")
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

print("Overlay tests passed")
