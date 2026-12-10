-- Development-only batch normalization; runtime and IDF generation share one implementation.
local root = assert(arg[1], "pass the LexiRead repository path")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path
local Tokens = require("lexiread/wsd/tokens")
for token in io.lines() do
    local normalized = Tokens.normal(token)
    io.write(Tokens.is_content(normalized) and normalized or "", "\n")
end
