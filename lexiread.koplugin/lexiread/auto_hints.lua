local AutoHints = {}

-- The mode is both a visibility floor and a page-density ceiling:
-- Few = strongest academic words only, Balanced = normal reading help,
-- More = include rare words with no W/S label.
local CAPS = { 1, 3, 5 }

function AutoHints.cap(mode)
    return CAPS[mode] or CAPS[2]
end

-- Every field stays independent. This is a rule set, not a weighted
-- "difficulty" score: W/S frequency decides exclusion, Communication 9000 is
-- a separate reading band, AWL only promotes a candidate inside the chosen
-- mode, and technical/subject labels are opt-in domain flags.
function AutoHints.classify(row, settings)
    settings = settings or {}
    if not row then return end
    if row.proper == 1 then return end
    if row.w_level == 1 or row.w_level == 2 or row.s_level == 1 or row.s_level == 2 then return end
    if (row.communication or 0) >= 3 then return end
    if row.domain_all == 1 then
        if row.technical == 1 and settings.technical ~= 1 then return end
        if row.subject == 1 and settings.subject ~= 1 then return end
    end

    local awl = row.awl == 1 and (settings.awl == nil or settings.awl == 1)
    local w, s = row.w_level, row.s_level
    local communication = row.communication or 0
    local length = row.length or #(row.word or "")
    local tier
    if (w == 3 or s == 3) and communication <= 2 then
        tier = 2
        if awl then tier = 1 end
    elseif not w and not s and communication == 1 and length >= 7 then
        tier = 2
    elseif not w and not s and communication == 0 and length >= 7 then
        tier = 3
    end
    if not tier then return end
    local mode = settings.mode or 2
    if tier > mode then return end
    return {
        tier = tier,
        -- Lower frequency value and lower Communication band are rarer.
        freq = math.min(w or 4, s or 4),
        communication = communication,
        awl = awl and 1 or 0,
        style = row.style or 0,
    }
end

return AutoHints
