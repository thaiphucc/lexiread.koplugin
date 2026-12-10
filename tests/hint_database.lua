local json = require("json")
local sha2 = require("ffi/sha2")
local sqlite = require("lua-ljsqlite3/init")
local WordLabels = require("lexiread/word_labels")

local root = arg[1] or "."
local glossary_arg, labels_arg, report_arg = arg[3], arg[4], arg[5]
if arg[2] == "hint_database" then
    glossary_arg, labels_arg, report_arg = arg[3], arg[4], arg[5]
elseif arg[2] and arg[2]:match("%.db$") then
    glossary_arg, labels_arg, report_arg = arg[2], arg[3], arg[4]
end
local function existing_db(path)
    if type(path) ~= "string" or path == "" then return end
    local file = io.open(path, "rb")
    if file then file:close(); return path end
end
local function find_db(name)
    local env_path = os.getenv(name == "hints" and "LEXIREAD_HINT_GLOSSARY" or "LEXIREAD_WORD_LABELS")
    if existing_db(env_path) then return env_path end
    local candidates = {
        root .. "/lexiread.koplugin/lexiread-" .. name .. ".db",
        ".lexiread-local/word-labels/candidate-345.db",
        "lexiread.koplugin/lexiread-" .. name .. ".db",
    }
    for _, candidate in ipairs(candidates) do
        local found = existing_db(candidate)
        if found then return found end
    end
end
local glossary_path = existing_db(glossary_arg) or find_db("hints")
local labels_path = existing_db(labels_arg) or find_db("word-labels")
local report_path = report_arg or os.getenv("LEXIREAD_HINT_REPORT")
    or (existing_db(".lexiread-local/word-labels") and ".lexiread-local/word-labels/full-hints-coverage.json")
    or (root .. "/.lexiread-local/word-labels/full-hints-coverage.json")

local function digest(path)
    assert(type(path) == "string" and path ~= "", "missing database path")
    local file = assert(io.open(path, "rb"), "cannot open " .. tostring(path))
    local data = file:read("*a")
    file:close()
    return sha2.sha256(data), #data
end

assert(glossary_path:match("%.db$"), "glossary path is not a DB: " .. tostring(glossary_path))
assert(labels_path:match("%.db$"), "labels path is not a DB: " .. tostring(labels_path))
local glossary_sha, glossary_bytes = digest(glossary_path)
local labels_sha, labels_bytes = digest(labels_path)
local db = assert(sqlite.open(glossary_path))
local labels = assert(WordLabels.open(nil, labels_path), "labels DB must open")

local counts = {}
for _, table_name in ipairs({ "entries", "entry_exact", "entry_provenance" }) do
    local stmt = assert(db:prepare("SELECT count(*) FROM " .. table_name .. ";"))
    local values, names = {}, {}
    assert(stmt:step(values, names))
    counts[table_name] = tonumber(values[1])
    stmt:close()
end
assert(counts.entries == 53636, "bundled hint DB must contain 53,636 entries")
assert(counts.entry_exact == counts.entries, "entry_exact count mismatch")
assert(counts.entry_provenance == counts.entries, "entry_provenance count mismatch")

local function scalar(sql)
    local stmt = assert(db:prepare(sql))
    local row = {}
    assert(stmt:step(row))
    stmt:close()
    return tonumber(row[1])
end
assert(scalar("SELECT count(*) FROM entry_provenance WHERE provenance='canonical' AND decision='canonical';") == 37032,
    "canonical provenance count mismatch")
assert(scalar("SELECT count(*) FROM entry_provenance WHERE provenance='official' AND decision='add';") == 16604,
    "official addition count mismatch")
assert(scalar("SELECT count(*) FROM entry_provenance WHERE decision='review';") == 0,
    "review-only entries must stay outside the runtime")
assert(scalar("SELECT count(*) FROM entry_provenance WHERE source_file LIKE 'english-wordnet-2025.zip/%';") == 66,
    "expected 66 Open English WordNet 2025 replacements")
assert(scalar("SELECT count(*) FROM entry_provenance WHERE source_refs LIKE '%oewn:2025:%';") == 66,
    "expected 66 OEWN-attributed replacements")
assert(scalar("SELECT count(*) FROM entry_provenance WHERE source_file LIKE 'english-wordnet-2025.zip/%' AND source_refs LIKE '%longman:%';") == 0,
    "OEWN replacements must not retain Longman references")

local oewn_rows = 0
local oewn_stmt = assert(db:prepare(
    "SELECT word,entry_key,pos,source_refs,source_file FROM entry_provenance"
    .. " WHERE source_file LIKE 'english-wordnet-2025.zip/%';"))
local oewn_values = {}
while oewn_stmt:step(oewn_values) do
    oewn_rows = oewn_rows + 1
    local word, entry_key, pos, source_refs, source_file = unpack(oewn_values)
    assert(entry_key == word, "OEWN replacement key mismatch: " .. tostring(word))
    assert(source_refs:match('^%["oewn:2025:%d%d%d%d%d%d%d%d%-[a-z]+"%]$'),
        "invalid OEWN reference: " .. tostring(word))
    local expected_file = ({
        noun = "english-wordnet-2025.zip/oewn2025/data.noun",
        verb = "english-wordnet-2025.zip/oewn2025/data.verb",
        adjective = "english-wordnet-2025.zip/oewn2025/data.adj",
        adverb = "english-wordnet-2025.zip/oewn2025/data.adv",
    })[pos]
    assert(source_file == expected_file, "OEWN source POS mismatch: " .. tostring(word))
end
oewn_stmt:close()
assert(oewn_rows == 66, "OEWN replacement row count mismatch")

local columns = {}
local info = assert(db:prepare("PRAGMA table_info(entry_provenance);"))
local values, names = {}, {}
while info:step(values, names) do columns[#columns + 1] = values[2] end
info:close()
assert(table.concat(columns, ",") == "word,provenance,entry_key,pos,source_refs,decision,source_file",
    "unexpected entry_provenance columns")

local provenance_counts, decision_counts, basis_counts = {}, {}, {}
local official_add, official_review = 0, 0
local errors, no_label, eligible, gloss_available = {}, 0, 0, 0
local seen_exact = {}
local processed = 0
local started = os.clock()
local lookup_stmt = assert(db:prepare(
    "SELECT p.word,p.provenance,p.entry_key,p.pos,p.source_refs,p.decision,p.source_file,"
    .. " e.short_def, e.difficulty FROM entry_provenance p"
    .. " JOIN entries e ON e.word = p.word COLLATE NOCASE ORDER BY p.word COLLATE BINARY;"))
local row = {}
local row_names = {}
while lookup_stmt:step(row, row_names) do
    processed = processed + 1
    local word, provenance, entry_key, pos, source_refs, decision, source_file = row[1], row[2], row[3], row[4], row[5], row[6], row[7]
    provenance_counts[provenance] = (provenance_counts[provenance] or 0) + 1
    decision_counts[decision] = (decision_counts[decision] or 0) + 1
    if provenance == "official" then
        if decision == "add" then official_add = official_add + 1 end
        if decision == "review" then official_review = official_review + 1 end
        if decision == "add" and (not source_refs or source_refs == "" or not source_file) then
            errors[#errors + 1] = "missing official provenance: " .. tostring(entry_key)
        end
    elseif provenance ~= "canonical" then
        errors[#errors + 1] = "unknown provenance: " .. tostring(word)
    end
    if not entry_key or entry_key == "" then
        errors[#errors + 1] = "missing entry_key: " .. tostring(word)
    end
    if processed % 2000 == 0 then
        labels:close()
        labels = assert(WordLabels.open(nil, labels_path), "reopen labels")
    end
    local label = labels:lookup(word)
    if not label then
        no_label = no_label + 1
    else
        basis_counts[label.band] = (basis_counts[label.band] or 0) + 1
        if label.band >= 5 then eligible = eligible + 1 end
        if label.specialist ~= 0 and label.specialist ~= 1 then
            errors[#errors + 1] = "invalid specialist flag: " .. word
        end
    end
    if row[8] and row[8] ~= "" then
        gloss_available = gloss_available + 1
    else
        errors[#errors + 1] = "missing gloss: " .. tostring(word)
    end
end
lookup_stmt:close()

local exact_stmt = assert(db:prepare("SELECT word FROM entry_exact ORDER BY word COLLATE BINARY;"))
local exact_count = 0
local exact_values, exact_names = {}, {}
while exact_stmt:step(exact_values, exact_names) do
    exact_count = exact_count + 1
    seen_exact[exact_values[1]] = true
end
exact_stmt:close()
assert(exact_count == counts.entry_exact, "entry_exact cursor count mismatch")
assert(seen_exact.MSSA == nil, "official review MSSA must not be imported")

local insulated = labels:lookup("insulated")
assert(insulated and insulated.canonical == "insulate", "insulated must resolve to insulate")
assert(labels:lookup("insulate").band == 5, "insulate must be Advanced")
assert(labels:lookup("definitives") == nil, "ambiguous alias must not be written")
local phrase = db:prepare("SELECT word FROM entry_exact WHERE word LIKE '% %' LIMIT 1;")
local phrase_values = {}
assert(phrase:step(phrase_values))
phrase:close()
assert(phrase_values[1], "official phrases must remain glossary/manual entries")

db:close()
labels:close()
assert(#errors == 0, table.concat(errors, "\n"))

local report = {
    glossary_path = glossary_path,
    glossary_sha256 = glossary_sha,
    glossary_bytes = glossary_bytes,
    labels_path = labels_path,
    labels_sha256 = labels_sha,
    labels_bytes = labels_bytes,
    counts = counts,
    exact_keys = exact_count,
    provenance_counts = provenance_counts,
    decision_counts = decision_counts,
    official_add = official_add,
    official_review = official_review,
    label_band_counts = basis_counts,
    no_label = no_label,
    eligible_band_5_plus = eligible,
    gloss_available = gloss_available,
    elapsed_seconds = os.clock() - started,
    errors = errors,
}
local report_dir = report_path:match("^(.*)[/\\][^/\\]+$")
if report_dir and report_dir ~= "" then
    os.execute('mkdir -p "' .. report_dir:gsub('"', '\\"') .. '"')
end
local output = assert(io.open(report_path, "wb"))
output:write(json.encode(report))
output:write("\n")
output:close()
print("HINT DATABASE PASS", json.encode({
    entries = counts.entries,
    exact = counts.entry_exact,
    provenance = counts.entry_provenance,
    official_add = official_add,
    no_label = no_label,
    eligible = eligible,
    gloss_available = gloss_available,
    seconds = report.elapsed_seconds,
}))
