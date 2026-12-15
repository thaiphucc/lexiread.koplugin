local WordLabels = require("lexiread/word_labels")
local sqlite = require("lua-ljsqlite3/init")

local root = assert(arg[1], "pass the repository root")
local db_path = os.tmpname() .. ".db"
os.remove(db_path)
local db = assert(sqlite.open(db_path))
local ok, err = pcall(function()
    return db:exec([[
        PRAGMA page_size=4096;
        CREATE TABLE entries(
            word TEXT PRIMARY KEY COLLATE NOCASE,
            cefr INTEGER, zipf_x100 INTEGER,
            l2_accuracy REAL, l2_nobs INTEGER, l2_rank INTEGER, l2_level INTEGER,
            l1_accuracy REAL, band INTEGER NOT NULL, band_basis TEXT NOT NULL,
            specialist INTEGER NOT NULL);
        CREATE TABLE forms(
            surface TEXT PRIMARY KEY COLLATE NOCASE,
            word TEXT NOT NULL REFERENCES entries(word),
            zipf_x100 INTEGER, l2_accuracy REAL, l2_nobs INTEGER, l2_rank INTEGER,
            l2_level INTEGER, l1_accuracy REAL, band INTEGER NOT NULL,
            band_basis TEXT NOT NULL, specialist INTEGER NOT NULL);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES('schema','1'),('version','1');
        INSERT INTO entries(word,cefr,zipf_x100,l2_accuracy,l2_nobs,band,band_basis,specialist) VALUES
            ('insulate',4,350,0.87,200,5,'l2',0), ('stoichiometry',NULL,200,NULL,NULL,6,'zipf',1),
            ('paparazzo',NULL,250,NULL,NULL,6,'zipf',1), ('shared',3,400,0.95,300,2,'l2',0),
            ('canonical_target',NULL,220,NULL,NULL,6,'zipf',1), ('fractional',NULL,NULL,NULL,NULL,5.5,'l2',0);
        INSERT INTO forms(surface,word,zipf_x100,l2_accuracy,l2_nobs,band,band_basis,specialist) VALUES
            ('insulate','insulate',350,0.87,200,5,'l2',0),
            ('insulated','insulate',340,0.84,210,5,'l2',0),
            ('stoichiometry','stoichiometry',200,NULL,NULL,6,'zipf',1),
            ('paparazzo','paparazzo',250,NULL,NULL,6,'zipf',1),
            ('paparazzi','paparazzo',260,NULL,NULL,3,'l2',0),
            ('shared','canonical_target',400,NULL,NULL,6,'zipf',1),
            ('canonical_target','canonical_target',220,NULL,NULL,6,'zipf',1),
            ('fractionals','fractional',NULL,NULL,NULL,3.5,'l2',0);
    ]])
end)
assert(ok, err)
db:close()

local labels = assert(WordLabels.open(root .. "/tests/fixtures/nonexistent", db_path))
local query_count = 0
local handle_query = getmetatable(labels).__index.query
getmetatable(labels).__index.query = function(self, kind, key)
    query_count = query_count + 1
    return handle_query(self, kind, key)
end
local exact = assert(labels:lookup("INSULATE"))
assert(exact.canonical == "insulate" and exact.band == 5 and exact.specialist == 0)
assert(exact.cefr == 4 and exact.zipf_x100 == 350 and exact.l2_accuracy == 0.87 and exact.l2_nobs == 200,
    "Exact lookup must expose model evidence fields")
assert(exact.form_zipf_x100 == nil and exact.form_l2_accuracy == nil,
    "Exact entry has no separate form evidence")
assert(query_count == 1, "A cold exact lookup must use one SQL point query")
assert(labels:lookup("INSULATE").canonical == "insulate")
assert(query_count == 1, "A warm exact lookup must not query SQL")
local alias = assert(labels:lookup("insulated"))
assert(alias.canonical == "insulate" and alias.band == 5)
assert(alias.cefr == 4 and alias.zipf_x100 == 340 and alias.l2_accuracy == 0.84
    and alias.l2_nobs == 210 and alias.form_zipf_x100 == 340
    and alias.form_l2_accuracy == 0.84 and alias.form_l2_nobs == 210,
    "Alias lookup must keep effective and form-specific evidence")
assert(query_count == 2, "A cold alias lookup must use one SQL point query")
assert(labels:lookup("insulated").canonical == "insulate")
assert(query_count == 2, "A warm alias lookup must not query SQL")
local before_miss = query_count
assert(labels:lookup("missing") == nil, "Genuine misses are negative cached")
assert(query_count == before_miss + 1, "A cold miss must use one SQL point query")
assert(labels:lookup("missing") == nil, "A warm miss must not query SQL")
assert(query_count == before_miss + 1, "A warm miss must not query SQL")
getmetatable(labels).__index.query = handle_query
local easier = assert(labels:lookup("paparazzi"))
assert(easier.canonical == "paparazzo" and easier.band == 3 and easier.specialist == 1,
    "Alias must use its form band while retaining canonical identity and specialist")
local exact_wins = assert(labels:lookup("shared"))
assert(exact_wins.canonical == "shared" and exact_wins.band == 2 and exact_wins.specialist == 0,
    "An exact entry must take precedence over an alias form")
local fractional, fractional_err = labels:lookup("fractionals")
assert(fractional == nil and fractional_err == "invalid label row",
    "Fractional alias bands must be rejected with the existing error")
local fractional_exact, exact_err = labels:lookup("fractional")
assert(fractional_exact == nil and exact_err == "invalid label row",
    "Fractional exact-entry bands must be rejected too")
labels:close()
assert(labels:lookup("insulate") == nil, "Closed handles do not answer")
os.remove(db_path)

local missing = WordLabels.open(root .. "/tests/fixtures/nonexistent")
assert(missing == nil, "Missing DB must disable auto hints")

local bad_path = os.tmpname() .. ".db"
os.remove(bad_path)
db = assert(sqlite.open(bad_path))
ok, err = pcall(function()
    return db:exec("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT); INSERT INTO meta VALUES('schema','999'),('version','1');")
end)
assert(ok, err)
db:close()
local bad = WordLabels.open(nil, bad_path)
assert(bad == nil, "Unsupported schema/version must disable auto hints")
os.remove(bad_path)

local bundled = assert(WordLabels.open(root .. "/lexiread.koplugin"),
    "Bundled labels must open")
assert(bundled:lookup("insulated").canonical == "insulate")
assert(bundled:lookup("conundrum").band == 6)
assert(bundled:lookup("definitive").band == 4)
assert(bundled:lookup("definitives") == nil)
assert(bundled:lookup("stoichiometry").specialist == 1)
assert(bundled:lookup("anaphylaxis").specialist == 1)
assert(bundled:lookup("eigenvalue").specialist == 0)
bundled:close()

print("Word labels tests passed")