local Schedule = { NEW_PER_DAY = 20 }

function Schedule.startOfDay(now, hour)
    local calendar = os.date("*t", now)
    calendar.hour, calendar.min, calendar.sec, calendar.isdst = tonumber(hour) or 0, 0, 0, nil
    local start = os.time(calendar)
    if start > now then
        calendar.day = calendar.day - 1
        calendar.isdst = nil
        start = os.time(calendar)
    end
    return start
end

return Schedule
