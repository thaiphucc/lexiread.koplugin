local sqlite = require("lua-ljsqlite3/init")
local Store = require("lexiread/store")
local Definitions = require("lexiread/definitions")

local function lookup(db, word, time, path, title, chapter, excerpt)
    assert(db:recordReadingLookup{
        word = word, time = time, path = path, title = title, chapter = chapter, excerpt = excerpt,
    })
end

local function createV1Fixture(conn)
    conn:exec([[
        CREATE TABLE settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
        CREATE TABLE words (
            key TEXT PRIMARY KEY, label TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'tracked' CHECK (status IN ('tracked', 'known', 'ignored')),
            lookup_count INTEGER NOT NULL DEFAULT 0, first_lookup INTEGER, last_lookup INTEGER
        );
        CREATE TABLE lookup_events (
            id INTEGER PRIMARY KEY, word_key TEXT NOT NULL REFERENCES words(key),
            looked_up_at INTEGER NOT NULL, source TEXT NOT NULL CHECK (source IN ('reading', 'history')),
            book_path TEXT NOT NULL, book_title TEXT NOT NULL, author TEXT NOT NULL,
            chapter TEXT NOT NULL, excerpt TEXT NOT NULL, locator TEXT NOT NULL
        );
        CREATE INDEX words_by_frequency ON words(lookup_count DESC, key);
        CREATE INDEX words_by_recency ON words(last_lookup DESC, key);
        CREATE INDEX lookup_timeline ON lookup_events(word_key, looked_up_at DESC, id DESC);
        INSERT INTO settings VALUES ('installed_at', 100), ('history_imported', 1), ('overlay_enabled', 1);
        INSERT INTO words VALUES ('wherewithal', 'Wherewithal', 'known', 2, 90, 110);
        INSERT INTO lookup_events VALUES
            (1, 'wherewithal', 90, 'history', '', 'Shared', '', '', '', ''),
            (2, 'wherewithal', 110, 'reading', '/first.epub', 'Shared', '', 'Opening', 'The means.', 'anchor');
        PRAGMA user_version = 1;
    ]])
    local trigger = conn:prepare([[
        CREATE TRIGGER update_word_stats AFTER INSERT ON lookup_events BEGIN
            UPDATE words SET
                lookup_count = lookup_count + 1,
                first_lookup = MIN(COALESCE(first_lookup, NEW.looked_up_at), NEW.looked_up_at),
                last_lookup = MAX(COALESCE(last_lookup, NEW.looked_up_at), NEW.looked_up_at),
                status = CASE WHEN status = 'known' AND NEW.source = 'reading' THEN 'tracked' ELSE status END
            WHERE key = NEW.word_key;
        END;
    ]])
    trigger:step()
    trigger:close()
end

local function testMigration()
    local conn = sqlite.open(":memory:")
    createV1Fixture(conn)
    local db = Store.open({ open = function() return conn end }, ":memory:", 200)
    assert(db.conn:rowexec("PRAGMA user_version;") == 5)
    assert(db:getSetting("installed_at") == 100 and db:getSetting("overlay_enabled") == 1)
    assert(db:getSetting("reopen_known") == 1)
    db:setSetting("hint_dictionary", "001")
    assert(db:getSetting("hint_dictionary") == "001")
    local imported, reason = db:importHistory({ { word = "Unseen", time = 10 } })
    assert(imported == 0 and reason == "already_imported")
    local word = db:getWord("wherewithal")
    assert(word.status == "known" and word.lookup_count == 2 and word.first_lookup == 90 and word.last_lookup == 110)
    local timeline = db:timeline(word.key, 2, 0)
    assert(timeline[1].excerpt == "The means." and timeline[1].locator == "anchor" and timeline[2].excerpt == "")
    assert(timeline[1].book_path == "/first.epub")

    lookup(db, "wherewithal", 210, "/first.epub", "Shared", "Opening", "A newer citation.")
    assert(db:getWord(word.key).status == "tracked" and db:getWord(word.key).lookup_count == 3)
    local summary = db:bookSummary("/first.epub", "Shared")
    assert(summary.lookups == 3 and summary.unique_words == 1 and summary.title_matched_history == 1)
    assert(summary.known_relookups == 1 and summary.unknown_status == 1)
    assert(summary.repeats[1].key == word.key and summary.repeats[1].lookups == 3)
    assert(summary.chapters[1].chapter == "Opening" and summary.chapters[1].lookups == 2)
    assert(summary.chapters[2].chapter == "" and summary.chapters[2].lookups == 1)

    db:setStatus(word.key, "known")
    db:setSetting("reopen_known", 0)
    lookup(db, "wherewithal", 220, "/first.epub", "Shared", "Closing", "Still counted.")
    assert(db:getWord(word.key).status == "known" and db:getWord(word.key).lookup_count == 4)
    lookup(db, "another", 225, "/second.epub", "Shared", "Beginning", "A different book.")
    summary = db:bookSummary("/first.epub", "Shared")
    assert(summary.lookups == 3 and summary.title_matched_history == 0 and summary.ambiguous_history == 1)
    assert(summary.known_relookups == 2 and summary.known_words[1].key == word.key)
    assert(db:bookSummary("/second.epub", "Shared").lookups == 1)
    assert(db:bookCount(word.key) == 1)
    assert(db:requestHint("Wherewithal") == "wherewithal")
    assert(db:getWord(word.key).status == "tracked" and db:getWord(word.key).lookup_count == 4)
    assert(db:requestedHints()[1].key == word.key)
    db:setStatus(word.key, "ignored")
    assert(#db:requestedHints() == 0)
    db:close()
end

local function testMigrationRollback()
    local path = LEXIREAD_TEST_DB
    if not path then return end
    local conn = sqlite.open(path)
    createV1Fixture(conn)
    conn:exec("CREATE TABLE definitions (reserved TEXT);")
    conn:close()

    local ok, err = pcall(Store.open, sqlite, path, 200)
    assert(not ok and tostring(err):find("definitions already exists", 1, true))
    conn = sqlite.open(path)
    assert(conn:rowexec("PRAGMA user_version;") == 1)
    assert(conn:rowexec([[SELECT COUNT(*) FROM pragma_table_info('lookup_events') WHERE name = 'was_known';]]) == 0)
    assert(conn:rowexec([[SELECT COUNT(*) FROM settings WHERE key = 'reopen_known';]]) == 0)
    conn:exec([[INSERT INTO lookup_events VALUES
        (3, 'wherewithal', 120, 'reading', '/first.epub', 'Shared', '', 'Opening', 'Retained schema.', 'anchor');]])
    assert(conn:rowexec("SELECT lookup_count FROM words WHERE key = 'wherewithal';") == 3)
    conn:close()
    assert(os.remove(path))
end

local function testDefinitionsAndReviews()
    local path = LEXIREAD_TEST_DB or ":memory:"
    local db = Store.open(sqlite, path, 100)
    local source = "Test dictionary"
    assert(db:importHistory({ { word = "Alpha", time = 90, title = "First" } }) == 1)
    lookup(db, "alpha", 111, "/first.epub", "First", "Beginning", "The first excerpt.")
    lookup(db, "alpha", 112, "/first.epub", "First", "Beginning", "Latest nonempty excerpt.")
    lookup(db, "ALPHA", 113, "/second.epub", "Second", "Opening", "")
    lookup(db, "Beta", 114, "/first.epub", "First", "Beginning", "")
    lookup(db, "Gamma", 115, "/first.epub", "First", "Beginning", "")
    lookup(db, "Ignored", 116, "/first.epub", "First", "Beginning", "")
    db:setStatus("ignored", "ignored")
    lookup(db, "ignored", 117, "/first.epub", "First", "Beginning", "")
    assert(db:getWord("ignored").status == "ignored" and db:getWord("ignored").lookup_count == 2)
    assert(db:bookCount("alpha") == 2)

    db:saveDefinition("unknown", source, "No such word", "No hint")
    assert(db:wordHint("unknown", source) == nil)
    db:saveDefinition("alpha", "Another dictionary", "Different meaning", "Different hint")
    assert(db:eligible(1, source).alpha == true and db:eligible(1, source).ignored == nil)
    local first, cursor = db:missingDefinitions(source, 1, 2)
    assert(#first == 2 and first[1].key == "alpha" and first[1].label == "Alpha" and cursor == "beta")
    local second, last = db:missingDefinitions(source, 1, 2, cursor)
    assert(#second == 1 and second[1].key == "gamma" and last == nil)
    db:saveDefinition("alpha", source, "Original definition", "Original hint")
    db:saveDefinition("alpha", source, "First letter\nA second sense", "First letter", "The full entry.\nA second sense.")
    db:saveDefinition("beta", source, "Second letter", "", "The complete entry for beta.")
    db:saveDefinition("gamma", source, "Third letter", "Third", "The complete entry for gamma.")
    db:saveDefinition("alpha", "Another dictionary", "Different meaning", "Different hint", "A preferred full entry.")
    local full, from = db:reviewEntry("alpha", "Another dictionary", source)
    assert(full == "A preferred full entry." and from == "Another dictionary")
    assert(db:reviewEntry("alpha", "Unavailable", source) == "The full entry.\nA second sense.")
    assert(db:wordHint("beta", source) == nil, "A full entry should not require a short inline hint")
    assert(db:wordHint("alpha", source) == "First letter" and db:wordHint("alpha", "test dictionary") == nil)
    assert(db:wordDefinition("alpha", source) == "First letter\nA second sense")
    local best_definition, best_source = db:bestDefinition("alpha", source)
    assert(best_definition == "First letter\nA second sense" and best_source == source)
    local fallback_definition, fallback_source = db:bestDefinition("beta", "missing-dictionary")
    assert(fallback_definition == "Second letter" and fallback_source == source, "A saved definition must remain visible when the selected source is unavailable")
    assert(db:latestExcerpt("alpha") == "Latest nonempty excerpt.")
    assert(db:eligible(1, source).alpha == "First letter" and db:eligible(1, source).beta == true)
    assert(#db:missingDefinitions(source, 1, 5) == 0)
    local without_hint = db:missingDefinitions(source, 1, 5, nil, true)
    assert(#without_hint == 1 and without_hint[1].key == "beta")

    assert(db:wordCount() == 4)
    db:createEligibleCards(2, source, 120, "beta")
    assert(#db:dueCards(120, 100, 3, 10) == 0)
    db:createEligibleCards(1, source, 120, "alpha")
    local due = db:dueCards(120, 100, 3, 10)
    assert(#due == 1 and due[1].key == "alpha")
    db:createEligibleCards(1, source, 120)
    db:createEligibleCards(1, "Another dictionary", 120)
    local for_hints = db:missingDefinitions("New dictionary", 3, 5)
    assert(#for_hints == 1 and for_hints[1].key == "alpha")
    local for_review = db:missingDefinitions("New dictionary", 3, 5, nil, false, true)
    assert(#for_review == 3 and for_review[2].key == "beta" and for_review[3].key == "gamma",
        "Existing cards still need full entries after the lookup threshold increases")
    assert(#db:dueCards(119, 100, 3, 10) == 0 and #db:dueCards(120, 100, 3, 10) == 3)
    assert(db:dueCount(120, 100, 3) == 3)
    assert(db:newCardsWaiting(120) == 3)
    assert(db:cardCount() == 3)
    due = db:dueCards(120, 100, 1, 10)
    local card = due[1]
    assert(#due == 1 and card.definition == "First letter\nA second sense" and card.dictionary == source)
    assert(card.excerpt == "Latest nonempty excerpt." and card.reviews == 0 and card.last_review == nil)
    local schedule = { due_at = 200, stability = 1.5, difficulty = 4.25 }
    local snapshot = { due_at = card.due_at, stability = card.stability,
        difficulty = card.difficulty, last_review = card.last_review, reviews = card.reviews }
    assert(not pcall(db.gradeCard, db, card, 5, 120, schedule))
    assert(db:dueCards(120, 100, 1, 10)[1].reviews == 0)
    assert(db:gradeCard(card, 3, 120, schedule))
    assert(db:newCardsWaiting(120) == 2)
    assert(db:undoGrade(card, snapshot))
    assert(db:dueCards(120, 100, 1, 10)[1].reviews == 0)
    assert(db:newCardsWaiting(120) == 3)
    assert(db.conn:rowexec("SELECT COUNT(*) FROM reviews;") == 0)
    assert(not db:undoGrade(card, snapshot))
    assert(db:gradeCard(card, 3, 120, schedule))
    assert(not db:gradeCard(card, 3, 200, schedule))
    assert(#db:dueCards(199, 100, 1, 10) == 0)
    assert(db:dueCount(120, 100, 3) == 2)

    if LEXIREAD_TEST_DB then
        db:close()
        local v2 = sqlite.open(path)
        v2:exec([[DROP TABLE lookup_senses;
            ALTER TABLE definitions DROP COLUMN entry;
            DROP INDEX words_with_requested_hints;
            ALTER TABLE words DROP COLUMN hint_requested;
            PRAGMA user_version = 2;]])
        v2:close()
        db = Store.open(sqlite, path, 900)
        assert(db.conn:rowexec("PRAGMA user_version;") == 5)
        assert(db:getSetting("installed_at") == 100)
        assert(db:wordDefinition("alpha", source) == "First letter\nA second sense")
        assert(db:reviewEntry("alpha", source) == nil, "A legacy summary is not a full entry")
        assert(#db:missingDefinitions(source, 1, 10) == 3, "Legacy summaries must be eligible for backfill")
    end
    due = db:dueCards(200, 100, 1, 10)
    assert(#due == 1 and due[1].key == "alpha" and due[1].last_review == 120 and due[1].reviews == 1)
    assert(due[1].due_at == 200 and due[1].stability == 1.5 and due[1].difficulty == 4.25)
    assert(db.conn:rowexec("SELECT COUNT(*) FROM reviews;") == 1)
    db:setStatus("alpha", "known")
    db:setStatus("beta", "ignored")
    assert(not db:gradeCard(due[1], 3, 200, schedule))
    assert(#db:dueCards(200, 100, 1, 10) == 0)
    due = db:dueCards(200, 200, 1, 10)
    assert(#due == 1 and due[1].key == "gamma")
    db:setStatus("alpha", "tracked")
    due = db:dueCards(200, 200, 1, 10)
    assert(#due == 2 and due[1].key == "alpha" and due[2].key == "gamma")
    assert(db:dueCount(200, 200, 1) == 2)

    -- New cards may be disabled or uncapped, and queue order is selectable.
    db:setStatus("alpha", "tracked")
    db:setStatus("beta", "tracked")
    db:setStatus("gamma", "tracked")
    assert(db:dueCount(120, 100, 0) == 0, "No new cards are introduced when the limit is zero")
    assert(#db:dueCards(120, 100, 0, 10) == 0)
    assert(db:dueCount(120, 100, -1) == 2, "A negative limit means no daily cap")
    assert(#db:dueCards(120, 100, -1, 10) == 2)
    local due_first = db:dueCards(200, 100, -1, 10, 0, 1)
    local new_first = db:dueCards(200, 100, -1, 10, 0, 2)
    local oldest = db:dueCards(200, 100, -1, 10, 0, 3)
    assert(due_first[1].key == "alpha", "Default keeps reviewed/due cards first")
    assert(new_first[1].key == "beta" or new_first[1].key == "gamma",
        "New-first must put a new card at the front")
    assert(oldest[1].key == "beta" and oldest[2].key == "gamma" and oldest[3].key == "alpha",
        "Oldest-first orders all cards by due date")
    local invalid_order = db:dueCards(200, 100, -1, 10, 0, 99)
    assert(invalid_order[1].key == due_first[1].key, "Unknown order falls back to due first")

    db:saveDefinition("alpha", source, "First letter\nA second sense", "First letter",
        "The full entry.\nA second sense.")
    local entry, dictionary, hint = db:reviewEntry("alpha", source)
    assert(entry and dictionary == source and hint == "First letter",
        "Review entries expose the saved short hint")
    db:close()
end

local function testLookupSenses()
    local db = Store.open(sqlite, ":memory:", 100)
    local first = db:recordReadingLookup{
        word = "bank", time = 110, path = "/book.epub", title = "Book",
        excerpt = "The canoe rested on the bank beside the water.",
    }
    local second = db:recordReadingLookup{
        word = "bank", time = 111, path = "/book.epub", title = "Book",
        excerpt = "The financial institution approved the loan.",
    }
    assert(type(first) == "number" and type(second) == "number" and first ~= second)
    local rows = {{
        dict = "WordNet Test", word = "bank",
        definition = "\nbank\n    n 1: sloping land beside a body of water;\n"
            .. "    2: a financial institution that accepts deposits\n",
    }}
    local land = assert(Definitions.selectSense(rows, "WordNet Test", "bank",
        "The canoe rested on the bank beside the water."))
    local finance = assert(Definitions.selectSense(rows, "WordNet Test", "bank",
        "The financial institution approved the loan."))
    assert(db:saveLookupSense(first, "WordNet Test", land.text))
    assert(db:saveLookupSense(second, "WordNet Test", finance.text))
    assert(db:lookupSense(first) == land.text)
    assert(db:lookupSense(second) == finance.text)
    assert(db:latestLookupSense("bank", "WordNet Test") == finance.text,
        "The latest lookup sense must use the latest lookup event")
    local third = db:recordReadingLookup{
        word = "bank", time = 112, path = "/book.epub", title = "Book", excerpt = "",
    }
    assert(db:latestLookupSense("bank", "WordNet Test") == nil,
        "A latest lookup without a selected sense must not reuse an older occurrence")
    assert(db:saveLookupSense(first, "Second Dictionary", "shore"))
    local preferred_sense, preferred_dictionary = db:lookupSense(first, "Second Dictionary")
    assert(preferred_sense == "shore" and preferred_dictionary == "Second Dictionary")
    assert(db:lookupSense(first, "Missing Dictionary") == "shore")
    assert(not db:saveLookupSense(999999, "WordNet Test", "no event"))
    assert(not db:saveLookupSense(first, "", "no dictionary"))
    assert(db:wordDefinition("bank", "WordNet Test") == nil,
        "Occurrence sense must not write the word-level definition")
    db:saveDefinition("bank", "WordNet Test", "word-level definition", "word-level hint")
    assert(db:wordDefinition("bank", "WordNet Test") == "word-level definition")
    db:write("DELETE FROM lookup_events WHERE id = ?;", first)
    assert(db:query("SELECT COUNT(*) AS total FROM lookup_senses WHERE event_id = ?;", first)[1].total == 0,
        "Deleting a lookup event must cascade to its occurrence senses")
    assert(third > second, "The latest lookup event id must be returned")
    db:close()

    local path = os.tmpname()
    local setup = Store.open(sqlite, path, 100)
    setup:close()
    local conn = sqlite.open(path)
    conn:exec("DROP TABLE lookup_senses; PRAGMA user_version = 4;")
    conn:close()
    local migrated = Store.open(sqlite, path, 100)
    assert(migrated.conn:rowexec("PRAGMA user_version;") == 5)
    assert(migrated.conn:rowexec([[SELECT COUNT(*) FROM sqlite_master
        WHERE type = 'table' AND name = 'lookup_senses';]]) == 1)
    migrated:close()
    os.remove(path)
end

testMigration()
testMigrationRollback()
testDefinitionsAndReviews()
testLookupSenses()
