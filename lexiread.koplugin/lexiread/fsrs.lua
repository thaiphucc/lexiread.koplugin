-- FSRS-6 memory model and published default weights:
-- https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm#fsrs-6
-- https://open-spaced-repetition.github.io/ts-fsrs/guide/model/fsrs-6
local FSRS = {}

local AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
local DAY = 24 * 60 * 60
local RETRY_DELAY = 10 * 60
-- https://github.com/open-spaced-repetition/fsrs-rs/blob/main/src/simulation.rs
local MIN_STABILITY, MAX_STABILITY = 0.0001, 36500
-- Keep the published zero-based indexes for comparison with the equations.
local w = {
    [0] = 0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194,
    0.001, 1.8722, 0.1666, 0.796, 1.4835, 0.0614, 0.2629,
    1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658, 0.1542,
}
local factor = 0.9 ^ (-1 / w[20]) - 1

local function clamp(value, lower, upper)
    return math.max(lower, math.min(value, upper))
end

local function initialDifficulty(rating)
    return w[4] - math.exp(w[5] * (rating - 1)) + 1
end

local function nextDifficulty(difficulty, rating)
    local change = -w[6] * (rating - GOOD) * (10 - difficulty) / 9
    return w[7] * initialDifficulty(EASY) + (1 - w[7]) * (difficulty + change)
end

local function nextStability(stability, difficulty, elapsed_days, rating)
    if elapsed_days == 0 then
        local gain = math.exp(w[17] * (rating - GOOD + w[18])) * stability ^ (-w[19])
        if rating >= HARD then gain = math.max(1, gain) end
        return stability * gain
    end

    local recall = (1 + factor * elapsed_days / stability) ^ (-w[20])
    if rating == AGAIN then
        local lapse = w[11] * difficulty ^ (-w[12]) * ((stability + 1) ^ w[13] - 1)
            * math.exp(w[14] * (1 - recall))
        return math.min(lapse, stability * math.exp(-w[17] * w[18]))
    end

    local hard_penalty = rating == HARD and w[15] or 1
    local easy_bonus = rating == EASY and w[16] or 1
    local gain = math.exp(w[8]) * (11 - difficulty) * stability ^ (-w[9])
        * (math.exp(w[10] * (1 - recall)) - 1) * hard_penalty * easy_bonus
    return stability * (1 + gain)
end

function FSRS.schedule(card, rating, now, options)
    assert(rating == AGAIN or rating == HARD or rating == GOOD or rating == EASY,
        "Invalid LexiRead review rating")
    options = options or {}

    local stability, difficulty
    if card.reviews == 0 then
        stability, difficulty = w[rating - 1], initialDifficulty(rating)
    else
        assert(type(card.stability) == "number" and card.stability >= MIN_STABILITY
            and card.stability <= MAX_STABILITY and type(card.difficulty) == "number"
            and card.difficulty >= 1 and card.difficulty <= 10 and type(card.last_review) == "number",
            "Invalid memory state for a reviewed LexiRead card")
        local elapsed_days = math.max(0, math.floor((now - card.last_review) / DAY))
        stability = nextStability(card.stability, card.difficulty, elapsed_days, rating)
        difficulty = nextDifficulty(card.difficulty, rating)
    end
    stability = clamp(stability, MIN_STABILITY, MAX_STABILITY)
    difficulty = clamp(difficulty, 1, 10)

    -- At the default 90% target, the forgetting curve reaches the target at
    -- stability days. Other targets scale only the interval, not memory state.
    local retention = clamp(tonumber(options.retention) or 0.9, 0.5, 0.99)
    local target_factor = retention ^ (-1 / w[20]) - 1
    local days = math.max(1, math.floor(stability * factor / target_factor + 0.5))
    if options.max_interval then
        days = math.min(days, math.max(1, tonumber(options.max_interval) or days))
    end
    local delay = rating == AGAIN and (tonumber(options.again_seconds) or RETRY_DELAY)
        or days * DAY
    return { due_at = now + delay, stability = stability, difficulty = difficulty }
end

return FSRS
