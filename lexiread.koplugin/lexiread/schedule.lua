local Schedule = { NEW_PER_DAY = 20 }

function Schedule.startOfDay(now, hour)
    local calendar = os.date("*t", now)
    calendar.hour, calendar.min, calendar.sec, calendar.isdst = tonumber(hour) or 0, 0, 0, nil
    local start = os.time(calendar)
    if start > now then start = start - 24 * 60 * 60 end
    return start
end

return Schedule
