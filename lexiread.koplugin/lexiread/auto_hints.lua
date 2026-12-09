local AutoHints = {}

-- Difficulty is one band from the labels DB. Specialist is an independent
-- topic flag and can only filter candidates; it never changes the band.
function AutoHints.classify(row, settings)
    if not row then return false end
    settings = settings or {}
    local band = tonumber(row.band)
    if not band then return false end
    local minimum = tonumber(settings.min_band) or 5
    if band < minimum then return false end
    if tonumber(row.specialist) == 1 and (tonumber(settings.include_specialist) or 1) ~= 1 then
        return false
    end
    return true
end

return AutoHints