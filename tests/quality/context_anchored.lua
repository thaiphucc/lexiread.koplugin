local root = assert(arg[1], "pass the repository root")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path

local Context = require("lexiread/context")
for _, name in ipairs({ "hasWord", "markFragment", "isComplete" }) do
    if type(Context[name]) ~= "function" then
        print("LEXIREAD QUALITY SKIP anchored context: Context." .. name .. " is unavailable")
        os.exit(3)
    end
end

local function width(max)
    return function(text) return #text <= max end
end

local late = "Many quiet minutes passed before anyone mentioned our opportunity."
local excerpt = Context.preview(late, width(28), "opportunity")
assert(excerpt:find("opportunity", 1, true) and excerpt:sub(1, #"…") == "…", excerpt)
assert(#excerpt <= 28 and late:sub(-#excerpt + #"… ") == excerpt:sub(#"… " + 1), excerpt)

local middle = "Long introductions and greetings preceded our opportunity to speak before dinner."
excerpt = Context.preview(middle, width(37), "opportunity")
assert(excerpt:find("opportunity", 1, true) and excerpt:sub(-#"…") == "…", excerpt)
assert(excerpt:find(" to ", 1, true), "When space permits, keep context on both sides: " .. excerpt)

local early = "Curious readers will find a complete demonstration later in the chapter."
excerpt = Context.preview(early, width(23), "curious")
assert(excerpt == "Curious readers will…", excerpt)

local negation = "Many perfectly ordinary remarks preceded Alice’s quiet reply."
excerpt = Context.preview(negation, width(29), "Alice's")
assert(excerpt:find("Alice’s", 1, true), excerpt)

local long = string.rep("word ", 130) .. "a last chance to ask."
excerpt = Context.preview(long, width(25), "chance")
assert(excerpt:find("chance", 1, true), excerpt)

local compound = "One extraordinaryword finished the example."
excerpt = Context.preview(compound, width(12), "extraordinaryword")
assert(excerpt == "…", excerpt)

assert(Context.preview("A saved passage about a different word.", width(16), "missing") == "A saved…")
assert(Context.hasWord("Mr. Bingley was a gentleman.", "gentleman"))
assert(not Context.hasWord("Mr. Bingley was gentlemanlike.", "gentleman"))
assert(Context.markFragment("her opportunity came in the afternoon") == "… her opportunity came in the afternoon…")
assert(Context.markFragment(Context.markFragment("her opportunity came")) == "… her opportunity came…")
assert(Context.markFragment("“The obsequious civility”") == "“The obsequious civility”")
assert(Context.isComplete("It was a fortunate day.") and not Context.isComplete("it was a fortunate day."))
assert(Context.markFragment("eBay sold the book.") == "eBay sold the book.")
local repeated_before = "We passed the bank before noon. Later we came to the "
assert(Context.sentence(repeated_before .. "bank of the river at dusk.", "bank", #repeated_before + 1)
    == "Later we came to the bank of the river at dusk.")


-- Regression: the inline path used to insert the selected word's fallback into
-- the wrong sentence when the same word occurred twice. Keep the exact offset
-- wiring covered without requiring a KOReader runtime.
local saved_logger, saved_util = package.loaded.logger, package.loaded.util
package.loaded.logger = { warn = function() end }
package.loaded.util = { UTF8_CHAR_PATTERN = "[%z\1-\127\194-\253][\128-\191]*" }
local saved_lookup = package.loaded["lexiread/lookup"]
package.loaded["lexiread/lookup"] = nil
local Lookup = require("lexiread/lookup")
local repeated_fallback = Lookup.fromInline({
    document = {
        file = "/books/reading.epub",
        getSelectedWordContext = function()
            return "We passed the bank before noon. Later we came to the", "of the river at dusk."
        end,
    },
}, 103, { text = "bank", pos0 = "selected", pos1 = "end" })
assert(repeated_fallback.excerpt == "Later we came to the bank of the river at dusk.", repeated_fallback.excerpt)
assert(repeated_fallback.target_byte == #"Later we came to the " + 1, repeated_fallback.target_byte)

local repeat_node = "Édouard found a curious shell. Later he faced a curious consequence."
local second_byte = assert(repeat_node:find("curious consequence", 1, true))
local node_event = Lookup.fromInline({
    document = { file = "/books/austen.epub", getTextFromXPointer = function() return repeat_node end },
}, 103, { text = "curious", pos0 = "node." .. (second_byte - 2), pos1 = "node.52" })
assert(node_event.excerpt == "Later he faced a curious consequence.", node_event.excerpt)
assert(node_event.target_byte == #"Later he faced a " + 1, node_event.target_byte)
local event = Lookup.fromInline({
    document = {
        file = "/books/repeated.epub",
        getSelectedWordContext = function()
            return "We passed the bank before noon. Later we came to the",
                "of the river at dusk."
        end,
    },
}, 123, { text = "bank", pos0 = "selected-bank", pos1 = "selected-bank-end" })
assert(event and event.excerpt == "Later we came to the bank of the river at dusk.", event and event.excerpt)
package.loaded["lexiread/lookup"] = saved_lookup
package.loaded.logger, package.loaded.util = saved_logger, saved_util
print("PASS lookup context: anchored previews, sentence selection and fragment marking")