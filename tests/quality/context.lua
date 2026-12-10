local root = assert(arg[1], "pass the repository root")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path

local Context = require("lexiread/context")

assert(Context.hasWord("We met in the US and in May.", "US"))
assert(Context.hasWord("We met in the US and in May.", "May"))
assert(Context.hasWord("We met in the US and in May.", "us"))
local function width(max)
    return function(text) return #text <= max end
end

local complete = 'Mr. Bennet asked, “Was it an opportunity?”'
assert(Context.sentence("The room fell quiet. " .. complete .. " He left.", "opportunity") == complete)
assert(Context.preview(complete, width(100)) == complete)

local austen = 'The room was quiet. Mr. Bingley said, “What a curious consequence!” Then he left.'
assert(Context.sentence(austen, "curious") == 'Mr. Bingley said, “What a curious consequence!”')
assert(Context.sentence("He stayed at No. 3. They were delighted.", "delighted") == "They were delighted.")
assert(Context.sentence("We spoke of fortune. There was no opportunity", "opportunity")
    == "There was no opportunity", "An old incomplete excerpt must still show the looked-up word")
assert(Context.preview("Every word has a place.", width(50)) == "Every word has a place.")
assert(Context.preview("A gentleman was standing in the room.", width(22)) == "A gentleman was…")
assert(Context.preview("Looooooooooooooooong word", width(12)) == "…")

print("PASS lookup context: portable sentence and preview")