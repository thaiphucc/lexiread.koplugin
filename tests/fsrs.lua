-- Run from the repository root with luajit tests/fsrs.lua.
package.path = "lexiread.koplugin/?.lua;" .. package.path

local FSRS = require("lexiread/fsrs")
local NOW = 1780000000
local DAY = 86400

local function previousReview(stability, difficulty, elapsed)
    return { stability = stability, difficulty = difficulty, last_review = NOW - elapsed, reviews = 1 }
end

local function approximately(actual, expected, name)
    assert(math.abs(actual - expected) < 1e-9,
        string.format("%s: expected %.12f, got %.12f", name, expected, actual))
end

-- Expected memory states calculated from the published FSRS-6 equations using
-- Python Decimal arithmetic. Due delays apply LexiRead's local review policy.
-- https://open-spaced-repetition.github.io/ts-fsrs/guide/model/fsrs-6
local vectors = {
    { "first Again", { reviews = 0 }, 1, 0.212, 6.4133, 600 },
    { "first Hard", { reviews = 0 }, 2, 1.2931, 5.112170705601, DAY },
    { "first Good", { reviews = 0 }, 3, 2.3065, 2.118103970459, 2 * DAY },
    { "first Easy clamps difficulty", { reviews = 0 }, 4, 8.2956, 1, 8 * DAY },

    { "short-term Again", previousReview(8.2956, 1, 600), 1, 2.562508168226, 7.026989569297, 600 },
    { "short-term Hard preserves stability", previousReview(8.2956, 1, 600), 2, 8.2956, 4.010608969297, 8 * DAY },
    { "short-term Good lasts until 24 hours", previousReview(8.2956, 1, DAY - 1), 3, 8.2956, 1, 8 * DAY },
    { "short-term Easy", previousReview(8.2956, 1, 600), 4, 13.046064691177, 1, 13 * DAY },

    { "overdue lapse", previousReview(8.2956, 1, 31 * DAY), 1, 1.675199855518, 7.026989569297, 600 },
    { "overdue Hard penalty", previousReview(8.2956, 1, 31 * DAY), 2, 50.076114483023, 4.010608969297, 50 * DAY },
    { "exactly 24 hours uses long-term recall", previousReview(8.2956, 1, DAY), 3, 13.485062611471, 1, 13 * DAY },
    { "overdue Easy bonus", previousReview(8.2956, 1, 31 * DAY), 4, 138.409875981465, 1, 138 * DAY },
    { "post-lapse cap", previousReview(0.1, 8, 30 * DAY), 1, 0.086746124662, 9.327841969297, 600 },
    { "stability floor", previousReview(0.0001, 10, 600), 1, 0.0001, 9.985228369297, 600 },
    { "one-day minimum interval", previousReview(0.0001, 10, 600), 3, 0.000192613691, 9.985228369297, DAY },
    { "maximum interval", previousReview(36500, 1, 31 * DAY), 3, 36500, 1, 36500 * DAY },
}

for _, vector in ipairs(vectors) do
    local name, card, rating, stability, difficulty, delay = unpack(vector)
    local result = FSRS.schedule(card, rating, NOW)
    approximately(result.stability, stability, name .. " stability")
    approximately(result.difficulty, difficulty, name .. " difficulty")
    assert(result.due_at == NOW + delay, name .. " due date")
end

local invalid_rating, rating_error = pcall(FSRS.schedule, { reviews = 0 }, 0, NOW)
assert(not invalid_rating and rating_error:find("Invalid LexiRead review rating", 1, true), "invalid rating fails")
local invalid_state, state_error = pcall(FSRS.schedule, { reviews = 1 }, 3, NOW)
assert(not invalid_state and state_error:find("Invalid memory state", 1, true), "reviewed card requires memory state")

print(string.format("FSRS-6: %d reference vectors and 2 invalid-input checks passed", #vectors))
-- Options must be opt-in: defaults preserve the published vectors above.
local baseline = FSRS.schedule({ reviews = 0 }, 3, NOW)
local explicit_defaults = FSRS.schedule({ reviews = 0 }, 3, NOW, {})
assert(explicit_defaults.due_at == baseline.due_at
    and explicit_defaults.stability == baseline.stability
    and explicit_defaults.difficulty == baseline.difficulty)

local longer = FSRS.schedule({ reviews = 0 }, 3, NOW, { retention = 0.80 })
assert(longer.stability == baseline.stability and longer.difficulty == baseline.difficulty,
    "Target retention must not change the memory state")
assert(longer.due_at > baseline.due_at, "A lower retention target lengthens the interval")

local shorter = FSRS.schedule({ reviews = 0 }, 3, NOW, { retention = 0.95 })
assert(shorter.due_at < baseline.due_at, "A higher retention target shortens the interval")

local capped = FSRS.schedule({ reviews = 0 }, 3, NOW, { max_interval = 1 })
assert(capped.due_at == NOW + DAY, "The maximum interval caps only the due date")
assert(capped.stability == baseline.stability, "The maximum interval leaves stability intact")

local retry = FSRS.schedule({ reviews = 0 }, 1, NOW, { again_seconds = 300 })
assert(retry.due_at == NOW + 300, "Again delay is configurable")

print("FSRS options tests passed")