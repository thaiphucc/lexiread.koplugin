local AutoHints = {}

local function legacyLevel(row)
    local w, s = row.w_level, row.s_level
    local communication = row.communication or 0
    if w == 1 or w == 2 or s == 1 or s == 2 or communication >= 3 then return end
    if (w == 3 or s == 3) and communication <= 2 then
        return row.awl == 1 and 1 or 2
    end
    if not w and not s and (row.length or #(row.word or "")) >= 7 then
        if communication == 1 then return 2 end
        if communication == 2 then return 3 end
    end
end

-- Difficulty is the bundled glossary's 1-5 frequency band (1 = hardest).
-- A level setting of N includes bands 1..N, so the default 3 shows hard and
-- intermediate vocabulary while leaving everyday words such as "core" alone.
--
-- Specialized (technical, subject, or academic) words are one category:
--   1 = include when the selected level reaches 2 (default)
--   2 = always include, using the word's own band
--   3 = exclude
function AutoHints.classify(row, settings)
    settings = settings or {}
    if not row or row.proper == 1 then return end
    local level = tonumber(row.difficulty) or legacyLevel(row)
    if not level then return end
    local specialized = row.awl == 1
        or (row.domain_all == 1 and (row.technical == 1 or row.subject == 1))
    local mode = settings.specialized or 1
    if specialized then
        if mode == 3 then return end
        if mode == 1 then level = math.max(2, level) end
    end
    local max_level = settings.level or settings.mode or 3
    if level > max_level then return end
    return {
        level = level,
        tier = math.min(level, 3),
        freq = level,
        communication = row.communication or 0,
        awl = row.awl == 1 and 1 or 0,
        style = row.style or 0,
        specialized = specialized and 1 or 0,
    }
end

return AutoHints