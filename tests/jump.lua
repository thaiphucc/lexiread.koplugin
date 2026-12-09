local saved = {}
local modules = { "libs/libkoreader-lfs", "apps/reader/readerui", "document/documentregistry", "lexiread/jump" }
for _, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local files = {}
package.loaded["libs/libkoreader-lfs"] = {
    attributes = function(path, field)
        if not files[path] then return nil end
        if field == "mode" then return "file" end
        return nil
    end,
}
package.loaded["document/documentregistry"] = {
    hasProvider = function(_, path) return path:match("%.epub$") ~= nil end,
}
local Jump = require("lexiread/jump")

local function event(path, locator)
    return { book_path = path, locator = locator }
end

local function ui(path, page)
    local jumped
    local target = {
        document = {
            file = path,
            getPageCount = function() return 10 end,
            getPageFromXPointer = function(_, xp)
                if xp ~= "bad" then return 4 end
            end,
        },
        rolling = {
            onGotoPage = function(_, value) jumped = { kind = "page", value = value } end,
            onGotoXPointer = function(_, value) jumped = { kind = "xpointer", value = value } end,
        },
    }
    return target, function() return jumped end
end

local function pluginFor(target)
    local notices = {}
    return {
        ui = target,
        notify = function(_, text) notices[#notices + 1] = text end,
    }, notices
end

local target, reason = Jump.resolve(event("/a.epub", "page:3"))
assert(target and target.kind == "page" and target.page == 3)
target, reason = Jump.resolve(event("/a.epub", "page:0"))
assert(not target and reason)
target, reason = Jump.resolve(event("/a.epub", ""))
assert(not target and reason)
target, reason = Jump.resolve(event("", "page:3"))
assert(not target and reason)

local reader, jumped = ui("/a.epub")
local plugin, notices = pluginFor(reader)
assert(Jump.to(plugin, event("/a.epub", "page:3")))
assert(jumped() and jumped().kind == "page" and jumped().value == 3)
assert(#notices == 0)

local reader2, jumped2 = ui("/a.epub")
local plugin2, notices2 = pluginFor(reader2)
local function mustStayOpen() error("A failed jump must keep the history open") end
assert(not Jump.to(plugin2, event("/a.epub", "page:11"), mustStayOpen))
assert(not jumped2())
assert(#notices2 == 1 and notices2[1]:find("outside", 1, true))

local reader3, jumped3 = ui("/a.epub")
local plugin3, notices3 = pluginFor(reader3)
assert(Jump.to(plugin3, event("/a.epub", "chapter:3")))
assert(jumped3() and jumped3().kind == "xpointer" and jumped3().value == "chapter:3")

local reader4, jumped4 = ui("/a.epub")
local plugin4, notices4 = pluginFor(reader4)
assert(not Jump.to(plugin4, event("/missing.epub", "page:3"), mustStayOpen))
assert(not jumped4())
assert(#notices4 == 1 and notices4[1]:find("no longer", 1, true))

local reader5, jumped5 = ui("/a.epub")
local new_reader5, new_jumped5 = ui("/b.epub")
local opened = false
reader5.switchDocument = function(_, path, seamless, after)
    assert(path == "/b.epub" and seamless == true)
    opened = true
    -- ReaderUI calls the callback with the new instance before assigning
    -- ReaderUI.instance, so expose only a stale instance here.
    package.loaded["apps/reader/readerui"] = { instance = nil }
    after(new_reader5)
end
files["/b.epub"] = true
local plugin5, notices5 = pluginFor(reader5)
local closed = false
assert(Jump.to(plugin5, event("/b.epub", "page:4"), function() closed = true end))
assert(opened and closed)
assert(new_jumped5() and new_jumped5().kind == "page" and new_jumped5().value == 4)
assert(#notices5 == 0)

do
    local reader, jumped = ui("/a.epub")
    reader.document.isXPointerInDocument = function() return false end
    local plugin, messages = pluginFor(reader)
    assert(not Jump.to(plugin, event("/a.epub", "stale-passage"), mustStayOpen))
    assert(not jumped() and messages[1]:find("no longer valid", 1, true))
end

do
    local reader = ui("/a.epub")
    reader.switchDocument = function() error("cannot switch") end
    local plugin, messages = pluginFor(reader)
    assert(not Jump.to(plugin, event("/b.epub", "page:4"), mustStayOpen))
    assert(messages[1]:find("could not open this book", 1, true))
end

local reader6, jumped6 = ui("/a.epub")
local plugin6, notices6 = pluginFor(reader6)
assert(not Jump.to(plugin6, { book_path = "/a.epub" }))
assert(not jumped6())
assert(#notices6 == 1)

-- Paged documents (PDF/CBZ) use ui.paging, not ui.rolling.
local paged_jumped
local paged = {
    document = { file = "/book.pdf", getPageCount = function() return 20 end },
    paging = { onGotoPage = function(_, page) paged_jumped = page end },
}
local paged_plugin = { ui = paged, notify = function() end }
assert(Jump.to(paged_plugin, event("/book.pdf", "page:7")))
assert(paged_jumped == 7)
local paged_reader = {
    document = { file = "/a.epub" },
    paging = paged.paging,
    rolling = {
        onGotoPage = function() error("rolling must not handle paged documents") end,
        onGotoXPointer = function() end,
    },
}
paged_reader.document.getPageCount = function() return 20 end
assert(Jump.to({ ui = paged_reader, notify = function() end }, event("/a.epub", "page:9")))
assert(paged_jumped == 9, "Page locators must prefer ui.paging")

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("Jump tests passed")
