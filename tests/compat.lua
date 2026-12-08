local Compat = require("lexiread/compat")

local function gesture(kind, x, y)
    return { handler = "onGesture", args = { { ges = kind, pos = { x = x, y = y } } } }
end

local originals = 0
local hits = 0
local seen_hit
local ui = {
    zenos = true,
    handleEvent = function(self, event)
        originals = originals + 1
        return "original"
    end,
}
local hit = { text = "conundrum" }
Compat.forwardInlineTaps(ui,
    function(x, y) return x == 10 and y == 20 and hit or nil end,
    function(gesture_arg, hit_arg)
        hits = hits + 1
        seen_hit = hit_arg
        assert(gesture_arg.ges == "tap")
        return true
    end)

assert(ui:handleEvent(gesture("tap", 10, 20)) == true, "a hint tap must be consumed")
assert(hits == 1 and originals == 0, "a hint tap must not reach the ZenOS guard")
assert(seen_hit == hit)

assert(ui:handleEvent(gesture("tap", 1, 2)) == "original", "a tap outside the hint must pass through")
assert(originals == 1 and hits == 1)
assert(ui:handleEvent(gesture("hold", 10, 20)) == "original", "only taps are forwarded")
assert(originals == 2 and hits == 1)

local fallback = {
    zenos = true,
    handleEvent = function() return "fallback" end,
}
local calls = 0
Compat.forwardInlineTaps(fallback,
    function() return hit end,
    function() calls = calls + 1; return false end)
assert(fallback:handleEvent(gesture("tap", 10, 20)) == "fallback", "an unhandled hit must fall through")
assert(calls == 1)

local plain = { handleEvent = function() return "plain" end }
local plain_handler = plain.handleEvent
Compat.forwardInlineTaps(plain, function() return hit end, function() return true end)
assert(plain.handleEvent == plain_handler, "non-ZenOS readers keep their own handler")

local once = {
    zenos = true,
    handleEvent = function() return "once" end,
}
local wrapper = once.handleEvent
Compat.forwardInlineTaps(once, function() return hit end, function() return true end)
local first = once.handleEvent
Compat.forwardInlineTaps(once, function() return nil end, function() return true end)
assert(once.handleEvent == first, "repeated registration must not stack wrappers")
Compat.releaseInlineTaps(once)
assert(once.handleEvent == wrapper, "release must restore the previous handler")

print("Compatibility tests passed")
