-- Development-only batch normalization; runtime and IDF generation share one implementation.
local root = assert(arg[1], "pass the LexiRead repository path")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path
local Words = require("lexiread/words")
local Tokens = require("lexiread/wsd/tokens")
for token in io.lines() do
    local normalized = Tokens.normal(token)
    if arg[2] == "phrase" and not Tokens.is_content(normalized) then
        normalized = Words.key(token)
    elseif not Tokens.is_content(normalized) then
        normalized = ""
    end
    io.write(normalized, "\n")
end
