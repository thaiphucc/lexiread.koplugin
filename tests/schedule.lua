local Schedule = require("lexiread/schedule")

local midday = os.time{ year = 2026, month = 8, day = 3, hour = 12, min = 30 }
local start = Schedule.startOfDay(midday)
local parts = os.date("*t", start)
assert(parts.hour == 0 and parts.min == 0 and parts.sec == 0, "The default day starts at local midnight")
local early = os.time{ year = 2026, month = 8, day = 3, hour = 3, min = 30 }
local late = os.time{ year = 2026, month = 8, day = 3, hour = 5, min = 30 }
local four = Schedule.startOfDay(early, 4)
assert(os.date("%H", four) == "04", "A custom day starts at the chosen hour")
assert(os.date("%d", four) == "02", "Before the chosen hour belongs to the previous review day")
assert(Schedule.startOfDay(late, 4) == os.time{ year = 2026, month = 8, day = 3, hour = 4, min = 0, sec = 0 })
assert(Schedule.startOfDay(midday, 0) == start)

-- Run with TZ=America/New_York to exercise the short spring-transition day.
local before_boundary = os.time{ year = 2026, month = 3, day = 8, hour = 3, min = 30 }
local previous_boundary = os.time{ year = 2026, month = 3, day = 7, hour = 4, min = 0 }
assert(Schedule.startOfDay(before_boundary, 4) == previous_boundary,
    "The previous review day starts at the configured local time across DST")

print("Schedule tests passed")
