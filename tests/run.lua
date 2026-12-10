local root = assert(arg[1], "pass the LexiRead repository path")
package.path = root .. "/lexiread.koplugin/?.lua;" .. package.path

local suites = { "tracker", "overlay", "store", "fsrs", "schedule", "definitions", "hints", "hint_database", "auto_hints_data", "compat", "jump", "updater_version", "updater_release", "updater_net", "updater_package", "updater_install", "updater_ui", "navigation", "library", "review", "bookstats", "listheader", "listchrome", "richtext", "auto_hints", "word_labels", "help", "main_behavior", "lesk", "lesk_observer", "lesk_baseline", "lesk_native", "lesk_stress", "wsd_tokens", "wsd_observer", "wsd_inventory", "wsd_idf", "wsd_signature_idf", "wsd_weighted", "wsd_policy", "wsd_bm25", "wsd_cosine", "wsd_lexical_data", "wsd_collocation", "wsd_pos", "wsd_native_adapter" }
if arg[2] then suites = { arg[2] } end
for _, suite in ipairs(suites) do
    LEXIREAD_TEST_DB = os.tmpname()
    local ok, err = xpcall(function() dofile(root .. "/tests/" .. suite .. ".lua") end, debug.traceback)
    os.remove(LEXIREAD_TEST_DB)
    LEXIREAD_TEST_DB = nil
    assert(ok, err)
    print("PASS " .. suite)
end
