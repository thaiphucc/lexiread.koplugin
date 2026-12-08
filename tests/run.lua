local root = assert(arg[1], "pass the LexiRead repository path")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path

local suites = { "tracker", "overlay", "store", "fsrs", "definitions", "compat", "navigation", "library", "review", "bookstats" }
if arg[2] then suites = { arg[2] } end
for _, suite in ipairs(suites) do
    LEXIREAD_TEST_DB = os.tmpname()
    local ok, err = xpcall(function() dofile(root .. "/tests/" .. suite .. ".lua") end, debug.traceback)
    os.remove(LEXIREAD_TEST_DB)
    LEXIREAD_TEST_DB = nil
    assert(ok, err)
    print("PASS " .. suite)
end
