local saved = {}
local modules = { "ui/widget/buttondialog", "ui/widget/infomessage", "ui/uimanager", "lexiread/help" }
for _, name in ipairs(modules) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local shown, closed = {}, {}
package.loaded["ui/widget/buttondialog"] = { new = function(_, opts) return opts end }
package.loaded["ui/widget/infomessage"] = { new = function(_, opts) return opts end }
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown[#shown + 1] = widget end,
    close = function(_, widget) closed[#closed + 1] = widget end,
}
local Help = require("lexiread/help")

local item = Help.attach({}, "Word difficulty", "Choose which words receive hints.")
assert(item.help_text:find("Word difficulty", 1, true))
assert(item.help_text:find("Choose which words", 1, true))
assert(item.help_title == "Word difficulty" and item.help_body == "Choose which words receive hints.")

Help.show("Review", "Review words due today.")
assert(#shown == 1 and shown[1].text:find("Review words due today.", 1, true))

local opened = 0
local row = Help.attach({ text = "Word", hold_callback = function() opened = opened + 1 end },
    "Word", "Tap to open the word. Hold for this help.")
Help.onMenuHold(row)
assert(#shown == 2 and shown[2].title:find("Word", 1, true))
assert(shown[2].buttons[1][1].text == "Open")
shown[2].buttons[1][1].callback()
assert(opened == 1 and #closed == 1)

local plain = { text = "About", help_title = "About", help_body = "LexiRead information." }
Help.onMenuHold(plain)
assert(#shown == 3 and shown[3].text:find("LexiRead information.", 1, true))

for _, name in ipairs(modules) do package.loaded[name] = saved[name] end
print("Help tests passed")