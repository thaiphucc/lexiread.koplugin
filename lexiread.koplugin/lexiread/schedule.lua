local Schedule = { NEW_PER_DAY = 20 }

function Schedule.startOfDay(now)
    local calendar = os.date("*t", now)
    calendar.hour, calendar.min, calendar.sec, calendar.isdst = 0, 0, 0, nil
    return os.time(calendar)
end

return Schedule
