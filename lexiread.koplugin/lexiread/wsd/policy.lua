local Policy = {}

function Policy.select(ranking, config)
    if not ranking or #ranking == 0 then return { status = "no_senses", fallback_reason = "no_senses" } end
    assert(type(config) == "table" and type(config.min_score) == "number" and type(config.min_margin) == "number",
        "WSD confidence thresholds must be configured")
    local best = ranking[1]
    local second = ranking[2] and ranking[2].score or 0
    local margin = best.score - second
    if best.score <= 0 or best.score < config.min_score then
        return { status = "weak_signal", fallback_reason = "weak_signal", confidence = margin }
    end
    if margin <= 1e-12 * math.max(1, math.abs(best.score)) or margin < config.min_margin then
        return { status = "tie", fallback_reason = "tie", confidence = margin }
    end
    return { status = "selected", sense_id = best.sense_id, gloss = best.gloss, confidence = margin }
end

return Policy
