local Version = require("lexiread/version")
local _ = require("gettext")

local Release = {}

local function asset_by_name(assets, name)
    if type(assets) ~= "table" then return nil end
    for _, asset in ipairs(assets) do
        if asset.name == name and type(asset.browser_download_url) == "string" then
            return asset
        end
    end
end

local function trusted_asset_url(url)
    return type(url) == "string"
        and url:match("^https://github%.com/thaiphucc/lexiread%.koplugin/releases/download/") ~= nil
end

function Release.from_github(body, installed)
    local ok, decoded = pcall(function() return require("json").decode(body) end)
    if not ok or type(decoded) ~= "table" then
        return nil, _("GitHub returned an unreadable release.")
    end
    if decoded.draft == true then return nil, _("The latest release is still a draft.") end
    if decoded.prerelease == true then return nil, _("The latest release is a prerelease.") end
    local tag = decoded.tag_name
    local remote = Version.parse(tag)
    if not remote then return nil, _("The release tag is not a valid version.") end
    if not Version.valid(installed) then return nil, _("The installed version is invalid.") end

    local published_at = type(decoded.published_at) == "string" and decoded.published_at or ""
    local notes = type(decoded.body) == "string" and decoded.body or ""
    local result = {
        tag = tag, version = remote, installed = installed,
        published_at = published_at, notes = notes,
    }
    if Version.is_newer(tag, installed) then
        result.status = "update"
    elseif Version.is_same(tag, installed) then
        result.status = "current"
        return result
    else
        result.status = "older"
        return result
    end

    local zip = asset_by_name(decoded.assets, "lexiread.koplugin.zip")
    local checksum = asset_by_name(decoded.assets, "lexiread.koplugin.zip.sha256")
    if not zip or not checksum then return nil, _("The release is missing the update archive or checksum.") end
    if not trusted_asset_url(zip.browser_download_url) or not trusted_asset_url(checksum.browser_download_url) then
        return nil, _("The release points to an untrusted download URL.")
    end
    result.size = tonumber(zip.size) or 0
    result.zip_url = zip.browser_download_url
    result.checksum_url = checksum.browser_download_url
    return result
end

function Release.size_label(bytes)
    bytes = tonumber(bytes) or 0
    if bytes >= 1024 * 1024 then return string.format("%.1f MB", bytes / (1024 * 1024)) end
    if bytes >= 1024 then return string.format("%.0f KB", bytes / 1024) end
    return string.format("%d B", bytes)
end

return Release
