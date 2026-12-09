local saved = {}
local modules = { "ui/widget/buttontable", "ui/widget/titlebar",
    "ui/widget/verticalgroup", "lexiread/listheader" }
for _, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local focus_rows = { { "title-left", "title-right" }, { "search", "filter", "sort" } }
package.loaded["ui/widget/verticalgroup"] = { extend = function()
    local class = {}
    class.__index = class
    function class:new(instance)
        return setmetatable(instance or {}, class)
    end
    function class:resetLayout() end
    function class:getSize() return { h = 20 } end
    return class
end }
package.loaded["ui/widget/titlebar"] = { new = function(_, opts)
    return { opts = opts, generateVerticalLayout = function() return { { "title" } } end }
end }
package.loaded["ui/widget/buttontable"] = { new = function(_, opts)
    -- ButtonTable only assigns .layout when Device:hasDPad() is true.
    return { opts = opts, buttons_layout = focus_rows, layout = nil }
end }
local ListHeader = require("lexiread/listheader")
local header = ListHeader:new()
for key, value in pairs({
    title_options = { title = "My words", width = 600 },
    actions = { { text = "Search" }, { text = "Filter" }, { text = "Sort" } },
}) do header[key] = value end
header:init()
assert(header[2], "ListHeader must construct its action ButtonTable")
local layout = header:generateVerticalLayout()
assert(layout[1][1] == "title")
assert(layout[2] == focus_rows[1] and layout[3] == focus_rows[2],
    "Touch-only ButtonTable rows must not break titlebar layout")

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("List header tests passed")