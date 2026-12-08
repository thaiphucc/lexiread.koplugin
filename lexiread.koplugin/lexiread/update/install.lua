local lfs = require("libs/libkoreader-lfs")
local ffiUtil = require("ffi/util")
local util = require("util")
local _ = require("gettext")

local Install = {}

function Install.root_from_source(source)
    if type(source) ~= "string" then return nil end
    local path = source:gsub("^@", "")
    local root = path:match("^(.*)[/\\]main%.lua$")
    if not root or root == "" then return nil end
    return ffiUtil.realpath(root) or root
end

function Install.unique_path(plugin_root, kind, now)
    return plugin_root .. "." .. kind .. "-" .. tostring(now or os.time())
end

function Install.replace(plugin_root, staging, backup, fs)
    fs = fs or {}
    local rename = fs.rename or os.rename
    local attributes = fs.attributes or lfs.attributes
    if type(plugin_root) ~= "string" or plugin_root == "" or attributes(plugin_root, "mode") ~= "directory" then
        return false, _("The installed plugin directory could not be found.")
    end
    if type(staging) ~= "string" or attributes(staging, "mode") ~= "directory" then
        return false, _("The update staging directory is missing.")
    end
    if attributes(backup, "mode") then
        return false, _("The recovery backup path already exists.")
    end
    local ok, err = rename(plugin_root, backup)
    if not ok then return false, err or _("Could not back up the installed plugin.") end
    ok, err = rename(staging, plugin_root)
    if ok then return true, backup end
    local restored = rename(backup, plugin_root)
    if not restored then
        return false, _("Installation failed and the automatic rollback also failed. The backup is at the recovery path.")
    end
    return false, err or _("Could not replace the installed plugin.")
end

function Install.cleanup(path)
    if not path then return end
    local ok = ffiUtil.purgeDir(path)
    if not ok then
        local remove = util.removeFile or os.remove
        pcall(remove, path)
    end
end

return Install
