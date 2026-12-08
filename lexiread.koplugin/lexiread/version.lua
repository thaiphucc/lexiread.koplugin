local Version = {}

local function parts(text)
    if type(text) ~= "string" then return nil end
    local major, minor, patch = text:match("^%s*[vV]?(%d+)%.(%d+)%.(%d+)%s*$")
    if not major then return nil end
    return { tonumber(major), tonumber(minor), tonumber(patch) }
end

function Version.parse(text)
    local value = parts(text)
    if not value then return nil end
    return { major = value[1], minor = value[2], patch = value[3] }
end

function Version.compare(left, right)
    local a, b = Version.parse(left), Version.parse(right)
    if not a or not b then return nil end
    for _, key in ipairs({ "major", "minor", "patch" }) do
        if a[key] ~= b[key] then return a[key] < b[key] and -1 or 1 end
    end
    return 0
end

function Version.is_newer(remote, installed)
    local result = Version.compare(remote, installed)
    return result ~= nil and result > 0
end

function Version.is_same(left, right)
    return Version.compare(left, right) == 0
end

function Version.valid(text)
    return Version.parse(text) ~= nil
end

return Version
