local mocked = {}
for name_index, name in ipairs({ "datastorage", "ui/widget/infomessage", "ui/widget/textviewer",
    "ui/uimanager", "ffi/archiver", "ffi/sha2", "lexiread/update/ui" }) do
    mocked[name] = package.loaded[name]
    package.loaded[name] = nil
end
package.loaded["datastorage"] = { getSettingsDir = function() return "/tmp" end }
local shown
package.loaded["ui/widget/infomessage"] = { new = function(_, opts) return opts end }
package.loaded["ui/widget/textviewer"] = { new = function(_, opts) return opts end }
package.loaded["ui/uimanager"] = {
    show = function(_, widget) shown = widget end,
    close = function() end,
    restartKOReader = function() end,
}
package.loaded["ffi/archiver"] = { Reader = { new = function() return {} end } }
package.loaded["ffi/sha2"] = { sha256 = function() return "" end }
local lfs = require("libs/libkoreader-lfs")
local UI = require("lexiread/update/ui")
UI._setAsyncRunnerForTests(function(_, task, done) done(true, task()) end)
local Net = require("lexiread/update/net")
local json = require("json")

local network = { isOnline = function() return true end, isConnected = function() return true end,
    runWhenOnline = function(_, callback) callback() end }
local original_network = package.loaded["ui/network/manager"]
package.loaded["ui/network/manager"] = network
local original_request = Net.request
local release_body = json.encode({
    tag_name = "v0.4.0", draft = false, prerelease = false,
    published_at = "2026-12-09T00:00:00Z", body = "Current",
    assets = {},
})
Net.request = function() return 200, {}, release_body end
local current_notices = {}
local current_plugin = {
    version = "0.4.0",
    database = function() return {
        getSetting = function() return nil end,
        setSetting = function() end,
    } end,
    notify = function(_, text) current_notices[#current_notices + 1] = text end,
    run = function(_, action) return action() end,
}
UI.check(current_plugin)
assert(#current_notices == 1 and current_notices[1]:find("up to date", 1, true), current_notices[1])

local update_body = json.encode({
    tag_name = "v0.5.0", draft = false, prerelease = false,
    published_at = "2026-12-09T00:00:00Z", body = "New things",
    assets = {
        { name = "lexiread.koplugin.zip", size = 2048,
          browser_download_url = "https://github.com/thaiphucc/lexiread.koplugin/releases/download/v0.5.0/lexiread.koplugin.zip" },
        { name = "lexiread.koplugin.zip.sha256", size = 80,
          browser_download_url = "https://github.com/thaiphucc/lexiread.koplugin/releases/download/v0.5.0/lexiread.koplugin.zip.sha256" },
    },
})
Net.request = function() return 200, {}, update_body end
local update_notices = {}
current_plugin.notify = function(_, text) update_notices[#update_notices + 1] = text end
UI.check(current_plugin)
assert(shown and shown.title == "LexiRead update", shown and shown.title)
assert(shown.text:find("Installed version: 0.4.0", 1, true), shown.text)
assert(shown.text:find("Available version: v0.5.0", 1, true), shown.text)
assert(shown.text:find("New things", 1, true), shown.text)
Net.request = original_request
package.loaded["ui/network/manager"] = original_network

-- Wi-Fi cancellation must not leave the updater permanently busy.
package.loaded["ui/network/manager"] = {
    isOnline = function() return false end,
    isConnected = function() return false end,
    runWhenOnline = function() end,
}
local cancelled_notices = {}
local cancelled_plugin = {
    version = "0.4.0",
    database = current_plugin.database,
    notify = function(_, text) cancelled_notices[#cancelled_notices + 1] = text end,
}
UI.check(cancelled_plugin)
package.loaded["ui/network/manager"] = network
Net.request = function() return 200, {}, release_body end
current_notices = {}
current_plugin.notify = function(_, text) current_notices[#current_notices + 1] = text end
UI.check(current_plugin)
assert(#current_notices == 1 and current_notices[1]:find("up to date", 1, true),
    "Cancelled Wi-Fi must release the update-check guard")
Net.request = original_request
package.loaded["ui/network/manager"] = original_network

local settings = { update_auto_check = 0 }
local plugin = {
    version = "0.4.0",
    setting = function(_, key, default) local value = settings[key]; if value == nil then return default end return value end,
    changeSetting = function(_, key, value) settings[key] = value end,
    database = function() return {
        getSetting = function(_, key) return settings[key] end,
        setSetting = function(_, key, value) settings[key] = value end,
    } end,
    run = function(_, action) return action() end,
}
local menu = UI.aboutMenu(plugin)
assert(#menu == 2)
assert(menu[1].text == "Check for updates" and menu[1].callback)
assert(menu[2].text == "Automatically check for updates")
assert(menu[2].checked_func() == false)
menu[2].callback()
assert(settings.update_auto_check == 1 and settings.update_last_check == 0)

local function tempdir()
    local path = os.tmpname()
    os.remove(path)
    assert(os.execute("mkdir -p '" .. path .. "'") == 0)
    return path
end
local backup = tempdir()
local file = assert(io.open(backup .. "/old.lua", "wb")); file:write("old"); file:close()
local notices = {}
local pending = {
    version = "0.4.0",
    setting = function(_, key, default) local value = settings[key]; if value == nil then return default end return value end,
    database = function() return {
        getSetting = function(_, key) return settings[key] end,
        setSetting = function(_, key, value) settings[key] = value end,
    } end,
    notify = function(_, text) notices[#notices + 1] = text end,
}
settings.update_pending_version = "v0.4.0"
settings.update_backup = backup
UI.startup(pending)
assert(settings.update_pending_version == "" and settings.update_backup == "")
assert(lfs.attributes(backup, "mode") == nil, "The active version must clear its recovery backup")

local notices2 = {}
pending.notify = function(_, text) notices2[#notices2 + 1] = text end
settings.update_pending_version = "v0.5.0"
UI.startup(pending)
assert(#notices2 == 1 and notices2[1]:find("Restart", 1, true))

local tmp = os.tmpname()
os.remove(tmp)
assert(os.execute("mkdir -p '" .. tmp .. "/plugin' '" .. tmp .. "/staging' '" .. tmp .. "/backup'") == 0)
local settings = {}
local restart_shown = false
local plugin = {
    plugin_root = tmp .. "/plugin",
    database = function()
        return {
            setSetting = function(_, key, value) settings[key] = value end,
        }
    end,
}
local reader = {}
function reader:open() return true end
function reader:close() end
UI.installVerified(plugin, {
    tag = "v0.5.0",
}, tmp .. "/downloaded.zip", tmp .. "/staging", tmp .. "/backup", 123, {
    reader = reader,
    inspect = function() return { files = {} } end,
    extract = function(_, _, destination)
        local file = assert(io.open(destination .. "/main.lua", "wb"))
        file:write("return {}")
        file:close()
        return true
    end,
    backup_database = function() return true, nil end,
    replace = function(root, staging, backup)
        local file = io.open(staging .. "/main.lua", "rb")
        assert(file, "staging payload missing")
        file:close()
        return true
    end,
    skip_cleanup = true,
    show_restart = function() restart_shown = true end,
})
assert(settings.update_pending_version == "v0.5.0")
assert(settings.update_backup == tmp .. "/backup")
assert(restart_shown, "Verified install must reach the restart prompt")
os.execute("rm -rf '" .. tmp .. "'")


for name, module in pairs(mocked) do package.loaded[name] = module end
print("Updater UI tests passed")
