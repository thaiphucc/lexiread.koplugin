local Words = require("lexiread/words")

local Store = {}
Store.__index = Store

local SCHEMA_V1 = [[
CREATE TABLE settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE words (
    key TEXT PRIMARY KEY, label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'tracked' CHECK (status IN ('tracked', 'known', 'ignored')),
    lookup_count INTEGER NOT NULL DEFAULT 0,
    first_lookup INTEGER, last_lookup INTEGER
);
CREATE INDEX words_by_frequency ON words(lookup_count DESC, key);
CREATE INDEX words_by_recency ON words(last_lookup DESC, key);
CREATE TABLE lookup_events (
    id INTEGER PRIMARY KEY, word_key TEXT NOT NULL REFERENCES words(key),
    looked_up_at INTEGER NOT NULL, source TEXT NOT NULL CHECK (source IN ('reading', 'history')),
    book_path TEXT NOT NULL, book_title TEXT NOT NULL, author TEXT NOT NULL,
    chapter TEXT NOT NULL, excerpt TEXT NOT NULL, locator TEXT NOT NULL
);
CREATE INDEX lookup_timeline ON lookup_events(word_key, looked_up_at DESC, id DESC);
]]

-- Settings leave SQLite affinity unspecified so a dictionary named "001"
-- stays text. Existing numeric settings retain their stored integer values.
local MIGRATE_V2 = [[
ALTER TABLE lookup_events ADD COLUMN was_known INTEGER CHECK (was_known IN (0, 1));
CREATE INDEX lookup_by_book ON lookup_events(book_path);
CREATE INDEX lookup_by_title ON lookup_events(book_title, book_path);
ALTER TABLE settings RENAME TO settings_v1;
CREATE TABLE settings (key TEXT PRIMARY KEY, value NOT NULL);
INSERT INTO settings SELECT key, value FROM settings_v1;
DROP TABLE settings_v1;
INSERT OR IGNORE INTO settings VALUES ('reopen_known', 1);
CREATE TABLE definitions (
    word_key TEXT NOT NULL REFERENCES words(key), dictionary TEXT NOT NULL,
    definition TEXT NOT NULL, hint TEXT NOT NULL,
    PRIMARY KEY (word_key, dictionary)
);
CREATE TABLE cards (
    word_key TEXT PRIMARY KEY, dictionary TEXT NOT NULL, due_at INTEGER NOT NULL,
    stability REAL, difficulty REAL, last_review INTEGER, reviews INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (word_key, dictionary) REFERENCES definitions(word_key, dictionary)
);
CREATE INDEX cards_by_due ON cards(due_at, word_key);
CREATE TABLE reviews (
    word_key TEXT NOT NULL REFERENCES cards(word_key), review_number INTEGER NOT NULL,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 4), reviewed_at INTEGER NOT NULL,
    PRIMARY KEY (word_key, review_number)
);
CREATE INDEX first_reviews_by_day ON reviews(reviewed_at) WHERE review_number = 1;
]]

-- The KOReader binding splits conn:exec input on semicolons. Prepare the
-- trigger as one statement so SQLite can parse the semicolon inside BEGIN.
local UPDATE_STATS = [[
CREATE TRIGGER update_word_stats AFTER INSERT ON lookup_events BEGIN
    UPDATE lookup_events SET was_known = (SELECT status = 'known' FROM words WHERE key = NEW.word_key)
    WHERE id = NEW.id AND NEW.source = 'reading';
    UPDATE words SET
        lookup_count = lookup_count + 1,
        first_lookup = MIN(COALESCE(first_lookup, NEW.looked_up_at), NEW.looked_up_at),
        last_lookup = MAX(COALESCE(last_lookup, NEW.looked_up_at), NEW.looked_up_at),
        status = CASE WHEN status = 'known' AND NEW.source = 'reading'
            AND (SELECT value FROM settings WHERE key = 'reopen_known') = 1 THEN 'tracked' ELSE status END
    WHERE key = NEW.word_key;
END;
]]

local function withStatement(conn, sql, action, ...)
    local stmt = conn:prepare(sql)
    local ok, result = pcall(action, stmt, ...)
    stmt:close()
    if not ok then error(result, 0) end
    return result
end

local function bindAndStep(stmt, ...)
    if select("#", ...) > 0 then stmt:bind(...) end
    return stmt:step()
end

local function collectRows(stmt, ...)
    if select("#", ...) > 0 then stmt:bind(...) end
    local rows = {}
    local values, names = {}, {}
    while stmt:step(values, names) do
        local row = {}
        for index, name in ipairs(names) do
            local value = values[index]
            -- LJSQLite3 returns INTEGER values as int64_t. All numeric fields
            -- in these result rows fit a Lua number and are used by native UI.
            row[name] = type(value) == "cdata" and tonumber(value) or value
        end
        rows[#rows + 1] = row
    end
    return rows
end

function Store:query(sql, ...)
    return withStatement(self.conn, sql, collectRows, ...)
end

function Store:write(sql, ...)
    return withStatement(self.conn, sql, bindAndStep, ...)
end

function Store:transaction(action, read_only)
    self.conn:exec(read_only and "BEGIN;" or "BEGIN IMMEDIATE;")
    local ok, result, detail = pcall(function()
        local value, status = action()
        self.conn:exec("COMMIT;")
        return value, status
    end)
    if not ok then
        local restored, err = pcall(self.conn.exec, self.conn, "ROLLBACK;")
        if not restored then error(tostring(result) .. "; rollback: " .. tostring(err), 0) end
        error(result, 0)
    end
    return result, detail
end

function Store.open(sqlite, path, now)
    local self = setmetatable({ conn = sqlite.open(path) }, Store)
    local ok, err = pcall(function()
        self.conn:exec("PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 250;")
        self:transaction(function()
            local version = tonumber(self.conn:rowexec("PRAGMA user_version;"))
            if version == 5 then return end
            if version ~= 0 and version ~= 1 and version ~= 2 and version ~= 3 and version ~= 4 then
                error("Unsupported LexiRead database schema: " .. tostring(version))
            end
            if version < 2 then
                if version == 0 then
                    self.conn:exec(SCHEMA_V1)
                    self:write("INSERT INTO settings VALUES ('installed_at', ?);", now)
                else
                    self.conn:exec("DROP TRIGGER update_word_stats;")
                end
                self.conn:exec(MIGRATE_V2)
                self:write(UPDATE_STATS)
            end
            if version < 3 then self.conn:exec("ALTER TABLE definitions ADD COLUMN entry TEXT;") end
            if version < 4 then
                self.conn:exec([[ALTER TABLE words ADD COLUMN hint_requested INTEGER NOT NULL DEFAULT 0
                    CHECK (hint_requested IN (0, 1));
                    CREATE INDEX words_with_requested_hints ON words(key) WHERE hint_requested = 1;
                    PRAGMA user_version = 4;]])
            end
            if version < 5 then
                self.conn:exec([[CREATE TABLE lookup_senses (
                    event_id INTEGER NOT NULL REFERENCES lookup_events(id) ON DELETE CASCADE,
                    dictionary TEXT NOT NULL,
                    sense TEXT NOT NULL,
                    PRIMARY KEY (event_id, dictionary)
                );
                PRAGMA user_version = 5;]])
            end
        end)
    end)
    if not ok then
        self:close()
        error(err, 0)
    end
    return self
end

function Store:backup(path)
    if type(path) ~= "string" or path == "" then return false, "invalid path" end
    local escaped = path:gsub("'", "''")
    local ok, err = pcall(self.conn.exec, self.conn, "VACUUM INTO '" .. escaped .. "';")
    if not ok then return false, err end
    return true
end

function Store:close()
    self.conn:close()
end

function Store:getSetting(key)
    local row = self:query("SELECT value FROM settings WHERE key = ?;", key)[1]
    return row and row.value
end

function Store:setSetting(key, value)
    self:write("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?);", key, value)
end

function Store:recordLookup(event, source)
    local key = Words.key(event.word)
    if key == "" then return false end
    self:write("INSERT OR IGNORE INTO words (key, label) VALUES (?, ?);", key, Words.clean(event.word))
    self:write([[INSERT INTO lookup_events
        (word_key, looked_up_at, source, book_path, book_title, author, chapter, excerpt, locator)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);]],
        key, event.time, source, event.path or "", event.title or "", event.author or "",
        event.chapter or "", event.excerpt or "", event.locator or "")
    local row = self:query("SELECT last_insert_rowid() AS id;")[1]
    return row and row.id or false
end

function Store:recordReadingLookup(event)
    return self:transaction(function() return self:recordLookup(event, "reading") end)
end

function Store:importHistory(entries)
    return self:transaction(function()
        if self:getSetting("history_imported") then return 0, "already_imported" end
        local cutoff = self:getSetting("installed_at")
        local count = 0
        for _, entry in ipairs(entries) do
            if entry.time < cutoff and self:recordLookup(entry, "history") then count = count + 1 end
        end
        self:setSetting("history_imported", 1)
        return count
    end)
end

function Store:getWord(key)
    return self:query("SELECT * FROM words WHERE key = ?;", key)[1]
end

function Store:bookCount(key)
    local row = self:query([[
        SELECT COUNT(*) AS total FROM (
            SELECT DISTINCT book_path AS book FROM lookup_events WHERE word_key = ? AND book_path <> ''
            UNION ALL
            SELECT DISTINCT history.book_title FROM lookup_events AS history
            WHERE history.word_key = ? AND history.book_path = '' AND history.book_title <> ''
              AND NOT EXISTS (
                SELECT 1 FROM lookup_events AS reading WHERE reading.word_key = history.word_key
                    AND reading.book_path <> '' AND reading.book_title = history.book_title
              )
        );]], key, key)[1]
    return row.total
end

function Store:timeline(key, limit, offset)
    return self:query([[SELECT id, looked_up_at, source, book_path, book_title, author, chapter,
        excerpt, locator FROM lookup_events WHERE word_key = ?
        ORDER BY looked_up_at DESC, id DESC LIMIT ? OFFSET ?;]],
        key, limit, offset)
end

function Store:setStatus(key, status)
    self:write([[UPDATE words SET status = ?,
        hint_requested = CASE WHEN ? = 'tracked' THEN hint_requested ELSE 0 END
        WHERE key = ?;]], status, status, key)
end

function Store:requestHint(word)
    local key = Words.key(word)
    if key == "" then return end
    self:write([[INSERT INTO words (key, label, hint_requested) VALUES (?, ?, 1)
        ON CONFLICT (key) DO UPDATE SET status = 'tracked', hint_requested = 1;]], key, Words.clean(word))
    return key
end

function Store:requestedHints()
    return self:query("SELECT key FROM words WHERE hint_requested = 1;")
end

local sorts = { count = "lookup_count DESC, key", recent = "last_lookup DESC, key", alphabet = "key" }

function Store:list(search, status, sort, limit, offset)
    local sql = [[SELECT * FROM words
        WHERE (? = '' OR instr(key, ?) > 0) AND (? = '' OR status = ?)
        ORDER BY ]] .. assert(sorts[sort]) .. " LIMIT ? OFFSET ?;"
    return self:query(sql, search, search, status, status, limit, offset)
end

function Store:eligible(threshold, dictionary)
    local words = {}
    for _, row in ipairs(self:query([[SELECT words.key, NULLIF(definitions.hint, '') AS hint
        FROM words LEFT JOIN definitions ON definitions.word_key = words.key AND definitions.dictionary = ?
        WHERE words.status = 'tracked' AND words.lookup_count >= ?;]], dictionary or "", threshold)) do
        words[row.key] = row.hint or true
    end
    return words
end

function Store:wordHint(key, dictionary)
    local row = self:query([[SELECT NULLIF(hint, '') AS hint FROM definitions
        WHERE word_key = ? AND dictionary = ?;]], key, dictionary or "")[1]
    return row and row.hint
end

function Store:wordDefinition(key, dictionary)
    local row = self:query([[SELECT NULLIF(definition, '') AS definition FROM definitions
        WHERE word_key = ? AND dictionary = ?;]], key, dictionary or "")[1]
    return row and row.definition
end

function Store:bestDefinition(key, preferred)
    if preferred and preferred ~= "" then
        local definition = self:wordDefinition(key, preferred)
        if definition then return definition, preferred end
    end
    local row = self:query([[SELECT NULLIF(definition, '') AS definition, dictionary FROM definitions
        WHERE word_key = ? AND definition <> '' ORDER BY dictionary LIMIT 1;]], key)[1]
    if row then return row.definition, row.dictionary end
end

function Store:latestExcerpt(key)
    local row = self:query([[SELECT excerpt, looked_up_at FROM lookup_events
        WHERE word_key = ? AND excerpt <> ''
        ORDER BY looked_up_at DESC, id DESC LIMIT 1;]], key)[1]
    if row then return row.excerpt, row.looked_up_at end
end

-- Store a selected sense for one lookup event, never as a word-level definition.
-- The gloss text is the persisted sense content; transient candidate indexes
-- from a dictionary response are not persisted as identity.
function Store:saveLookupSense(event_id, dictionary, sense)
    if not event_id or not dictionary or dictionary == "" or not sense or sense == "" then return false end
    self:write([[INSERT OR REPLACE INTO lookup_senses (event_id, dictionary, sense)
        SELECT id, ?, ? FROM lookup_events WHERE id = ?;]], dictionary, sense, event_id)
    return self.conn:rowexec("SELECT changes();") > 0
end

-- Prefer the selected dictionary, then fall back to any saved dictionary so
-- a missing source setting does not hide an occurrence-specific result.
function Store:lookupSense(event_id, preferred)
    if not event_id then return nil end
    local row
    if preferred and preferred ~= "" then
        row = self:query([[SELECT dictionary, sense FROM lookup_senses
            WHERE event_id = ?
            ORDER BY CASE dictionary WHEN ? THEN 0 ELSE 1 END, dictionary LIMIT 1;]], event_id, preferred)[1]
    else
        row = self:query([[SELECT dictionary, sense FROM lookup_senses
            WHERE event_id = ? ORDER BY dictionary LIMIT 1;]], event_id)[1]
    end
    if row then return row.sense, row.dictionary end
end

function Store:latestLookupSense(key, preferred)
    local event = self:query([[SELECT id FROM lookup_events
        WHERE word_key = ? ORDER BY looked_up_at DESC, id DESC LIMIT 1;]], key)[1]
    if not event then return nil end
    return self:lookupSense(event.id, preferred)
end

function Store:saveDefinition(key, dictionary, definition, hint, entry)
    if dictionary == "" or definition == "" then return end
    self:write([[INSERT INTO definitions (word_key, dictionary, definition, hint, entry)
        SELECT key, ?, ?, ?, ? FROM words WHERE key = ?
        ON CONFLICT (word_key, dictionary) DO UPDATE SET definition = excluded.definition,
            hint = excluded.hint, entry = COALESCE(excluded.entry, definitions.entry);]],
        dictionary, definition, hint or "", entry, key)
end

function Store:reviewEntry(key, preferred, fallback)
    local row = self:query([[SELECT entry, dictionary, hint FROM definitions
        WHERE word_key = ? AND entry <> ''
        ORDER BY CASE dictionary WHEN ? THEN 0 WHEN ? THEN 1 ELSE 2 END, dictionary LIMIT 1;]],
        key, preferred or "", fallback or "")[1]
    if row then return row.entry, row.dictionary, row.hint end
end

-- A page's cursor depends on the last key, even when a dictionary had no
-- result for that key. Callers can advance without marking misses as cached.
function Store:missingDefinitions(dictionary, threshold, limit, after_key, include_missing_hints, include_existing_cards)
    if not dictionary or dictionary == "" or limit <= 0 then return {} end
    local rows = self:query([[SELECT key, label FROM words
        WHERE status = 'tracked' AND key > ?
          AND (lookup_count >= ? OR (? = 1 AND EXISTS (
              SELECT 1 FROM cards WHERE word_key = words.key)))
          AND NOT EXISTS (SELECT 1 FROM definitions
                          WHERE word_key = words.key AND dictionary = ? AND entry <> ''
                              AND (? = 0 OR hint <> ''))
        ORDER BY key LIMIT ?;]], after_key or "", threshold, include_existing_cards and 1 or 0,
        dictionary, include_missing_hints and 1 or 0, limit + 1)
    if #rows <= limit then return rows end
    rows[limit + 1] = nil
    return rows, rows[limit].key
end

function Store:createEligibleCards(threshold, dictionary, now, key)
    if not dictionary or dictionary == "" then return end
    local sql = [[INSERT INTO cards (word_key, dictionary, due_at)
        SELECT words.key, definitions.dictionary, ? FROM words JOIN definitions ON definitions.word_key = words.key
        WHERE words.status = 'tracked' AND words.lookup_count >= ? AND definitions.dictionary = ?]]
    local args = { now, threshold, dictionary }
    if key then
        sql = sql .. " AND words.key = ?"
        args[#args + 1] = key
    end
    self:write(sql .. " ON CONFLICT (word_key) DO NOTHING;", unpack(args))
end

function Store:wordCount()
    return self:query("SELECT COUNT(*) AS total FROM words;")[1].total
end

function Store:cardCount()
    return self:query("SELECT COUNT(*) AS total FROM cards;")[1].total
end

function Store:newCardsWaiting(now)
    return self:query([[
        SELECT COUNT(*) AS total FROM cards
        JOIN words ON words.key = cards.word_key
        JOIN definitions ON definitions.word_key = cards.word_key
            AND definitions.dictionary = cards.dictionary
        WHERE cards.due_at <= ? AND cards.reviews = 0 AND words.status = 'tracked';]],
        now)[1].total
end

local QUEUE_ORDERS = {
    [1] = "reviews = 0, due_at, word_key",
    [2] = "reviews = 0 DESC, due_at, word_key",
    [3] = "due_at, word_key",
}

local RESULT_ORDERS = {
    [1] = "cards.reviews = 0, cards.due_at, cards.word_key",
    [2] = "cards.reviews = 0 DESC, cards.due_at, cards.word_key",
    [3] = "cards.due_at, cards.word_key",
}

local function newLimit(max_new)
    return max_new ~= nil and max_new < 0 and "-1"
        or "MAX(0, ? - (SELECT COUNT(*) FROM reviews WHERE review_number = 1 AND reviewed_at >= ?))"
end

local function newLimitArgs(now, day_start, max_new, ...)
    if max_new ~= nil and max_new < 0 then
        return now, ...
    end
    return now, max_new, day_start, ...
end

function Store:dueCount(now, day_start, max_new)
    max_new = max_new == nil and 20 or max_new
    local row = self:query(string.format([[
        WITH ready AS (
            SELECT cards.word_key, cards.due_at, cards.reviews
            FROM cards JOIN words ON words.key = cards.word_key
            JOIN definitions ON definitions.word_key = cards.word_key
                AND definitions.dictionary = cards.dictionary
            WHERE cards.due_at <= ? AND words.status = 'tracked'
        ), new_cards AS (
            SELECT * FROM ready WHERE reviews = 0 ORDER BY due_at, word_key
            LIMIT %s
        )
        SELECT (SELECT COUNT(*) FROM ready WHERE reviews > 0)
            + (SELECT COUNT(*) FROM new_cards) AS total;]], newLimit(max_new)),
        newLimitArgs(now, day_start, max_new))[1]
    return row.total
end

function Store:dueCards(now, day_start, max_new, limit, offset, order)
    max_new = max_new == nil and 20 or max_new
    local order_index = tonumber(order) or 1
    local queue_order = QUEUE_ORDERS[order_index] or QUEUE_ORDERS[1]
    local result_order = RESULT_ORDERS[order_index] or RESULT_ORDERS[1]
    return self:query(string.format([[
        WITH ready AS (
            SELECT cards.word_key, cards.due_at, cards.reviews
            FROM cards JOIN words ON words.key = cards.word_key
            WHERE cards.due_at <= ? AND words.status = 'tracked'
        ), new_cards AS (
            SELECT * FROM ready WHERE reviews = 0 ORDER BY due_at, word_key
            LIMIT %s
        ), queue AS (
            SELECT * FROM (SELECT * FROM ready WHERE reviews > 0 UNION ALL SELECT * FROM new_cards)
            ORDER BY %s LIMIT ? OFFSET ?
        )
        SELECT words.key, words.label, definitions.definition, cards.dictionary,
            COALESCE((SELECT excerpt FROM lookup_events AS event
                WHERE event.word_key = cards.word_key AND event.source = 'reading' AND event.excerpt <> ''
                ORDER BY event.looked_up_at DESC, event.id DESC LIMIT 1), '') AS excerpt,
            cards.due_at, cards.stability, cards.difficulty, cards.last_review, cards.reviews
        FROM queue JOIN cards ON cards.word_key = queue.word_key JOIN words ON words.key = queue.word_key
        JOIN definitions ON definitions.word_key = queue.word_key AND definitions.dictionary = cards.dictionary
        ORDER BY %s;]], newLimit(max_new), queue_order, result_order),
        newLimitArgs(now, day_start, max_new, limit, offset or 0))
end

function Store:reviewCard(key)
    return self:query([[SELECT words.key, words.label, definitions.definition, definitions.hint,
        cards.dictionary,
        COALESCE((SELECT excerpt FROM lookup_events AS event
            WHERE event.word_key = cards.word_key AND event.source = 'reading' AND event.excerpt <> ''
            ORDER BY event.looked_up_at DESC, event.id DESC LIMIT 1), '') AS excerpt,
        cards.due_at, cards.stability, cards.difficulty, cards.last_review, cards.reviews
        FROM cards
        JOIN words ON words.key = cards.word_key
        JOIN definitions ON definitions.word_key = cards.word_key
            AND definitions.dictionary = cards.dictionary
        WHERE cards.word_key = ? AND words.status = 'tracked';]], key)[1]
end


function Store:gradeCard(card, rating, now, schedule)
    return self:transaction(function()
        self:write([[UPDATE cards SET due_at = ?, stability = ?, difficulty = ?, last_review = ?, reviews = reviews + 1
            WHERE word_key = ? AND reviews = ? AND due_at <= ?
              AND EXISTS (SELECT 1 FROM words WHERE key = cards.word_key AND status = 'tracked');]],
            schedule.due_at, schedule.stability, schedule.difficulty, now, card.key, card.reviews, now)
        if self.conn:rowexec("SELECT changes();") == 0 then return false end
        self:write([[INSERT INTO reviews (word_key, review_number, rating, reviewed_at) VALUES (?, ?, ?, ?);]],
            card.key, card.reviews + 1, rating, now)
        return true
    end)
end

function Store:undoGrade(card, previous)
    if not previous then return false end
    local expected_reviews = (previous.reviews or 0) + 1
    return self:transaction(function()
        local current = self:query("SELECT reviews FROM cards WHERE word_key = ?;", card.key)[1]
        if not current or current.reviews ~= expected_reviews then return false end
        self:write("DELETE FROM reviews WHERE word_key = ? AND review_number = ?;",
            card.key, expected_reviews)
        if self.conn:rowexec("SELECT changes();") == 0 then return false end
        self:write([[UPDATE cards SET due_at = ?, stability = ?, difficulty = ?, last_review = ?, reviews = ?
            WHERE word_key = ? AND reviews = ?;]],
            previous.due_at, previous.stability, previous.difficulty, previous.last_review,
            previous.reviews or 0, card.key, expected_reviews)
        if self.conn:rowexec("SELECT changes();") == 0 then error("LexiRead undo conflict") end
        return true
    end)
end

-- The open file supplies one title-to-path match. A second observed path
-- with that title makes imported history ambiguous for this file.
local BOOK_EVENTS = [[
    WITH book(path, title) AS (VALUES (?, ?)),
    matching_title AS (
        SELECT title FROM book WHERE path <> '' AND title <> '' AND NOT EXISTS (
            SELECT 1 FROM lookup_events WHERE book_title = book.title AND book_path <> '' AND book_path <> book.path
        )
    ), book_events AS (
        SELECT * FROM lookup_events
        WHERE book_path <> '' AND book_path = (SELECT path FROM book)
        UNION ALL
        SELECT * FROM lookup_events
        WHERE book_path = '' AND source = 'history' AND book_title = (SELECT title FROM matching_title)
    )
]]

function Store:bookLookups(path, title, limit, offset)
    return self:query(BOOK_EVENTS .. [[
        SELECT book_events.*, words.label FROM book_events
        JOIN words ON words.key = book_events.word_key
        ORDER BY looked_up_at DESC, id DESC LIMIT ? OFFSET ?;]], path, title, limit, offset)
end

function Store:bookWords(path, title, limit, offset)
    return self:query(BOOK_EVENTS .. [[
        SELECT words.key, words.label, COUNT(*) AS lookups FROM book_events
        JOIN words ON words.key = book_events.word_key GROUP BY words.key
        ORDER BY lookups DESC, words.key LIMIT ? OFFSET ?;]], path, title, limit, offset)
end

function Store:bookSummary(path, title)
    return self:transaction(function()
        local summary = self:query(BOOK_EVENTS .. [[
            SELECT COUNT(*) AS lookups, COUNT(DISTINCT word_key) AS unique_words,
                COUNT(CASE WHEN book_path = '' THEN 1 END) AS title_matched_history,
                COUNT(CASE WHEN was_known = 1 THEN 1 END) AS known_relookups,
                COUNT(CASE WHEN source = 'reading' AND was_known IS NULL THEN 1 END) AS unknown_status,
                (SELECT COUNT(*) FROM lookup_events JOIN book ON lookup_events.book_title = book.title
                    WHERE lookup_events.book_path = '' AND lookup_events.source = 'history'
                        AND book.path <> '' AND book.title <> '' AND NOT EXISTS (SELECT 1 FROM matching_title))
                    AS ambiguous_history
            FROM book_events;]], path, title)[1]
        summary.repeats = self:query(BOOK_EVENTS .. [[
            SELECT words.key, words.label, COUNT(*) AS lookups FROM book_events
            JOIN words ON words.key = book_events.word_key GROUP BY words.key HAVING COUNT(*) > 1
            ORDER BY lookups DESC, words.key LIMIT 10;]], path, title)
        summary.chapters = self:query(BOOK_EVENTS .. [[
            SELECT chapter, COUNT(*) AS lookups FROM book_events GROUP BY chapter
            ORDER BY chapter = '', lookups DESC, chapter;]], path, title)
        summary.known_words = self:query(BOOK_EVENTS .. [[
            SELECT words.key, words.label, COUNT(*) AS lookups FROM book_events
            JOIN words ON words.key = book_events.word_key WHERE was_known = 1 GROUP BY words.key
            ORDER BY lookups DESC, words.key LIMIT 10;]], path, title)
        return summary
    end, true)
end

return Store
