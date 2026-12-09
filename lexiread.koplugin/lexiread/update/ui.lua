local DataStorage = require("datastorage")
local InfoMessage = require("ui/widget/infomessage")
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local T = require("ffi/util").template
local _ = require("gettext")

local Archiver = require("ffi/archiver")
local sha2 = require("ffi/sha2")
local Version = require("lexiread/version")
local Release = require("lexiread/update/release")
local Net = require("lexiread/update/net")
local Package = require("lexiread/update/package")
local Install = require("lexiread/update/install")
local RichText = require("lexiread/richtext")

local UI = {}
local API_URL = "https://api.github.com/repos/thaiphucc/lexiread.koplugin/releases/latest"
local CHECK_INTERVAL = 24 * 60 * 60
local busy = false

local function user_agent(plugin)
    return "LexiRead/" .. tostring(plugin.version or "unknown") .. " (KOReader)"
end

local function notify(plugin, text, timeout)
    if text and text ~= "" and plugin.notify then plugin:notify(text, timeout) end
end

local function progress(text)
    local widget = InfoMessage:new{ text = text }
    UIManager:show(widget)
    return widget
end

local function close_progress(widget)
    if widget then UIManager:close(widget) end
end

local async_runner

local function async_network(widget, task, done)
    -- A blocking HTTPS call on the UI coroutine freezes input and leaves the
    -- progress message unpainted. Run only the network transfer in KOReader's
    -- subprocess; keep verification and installation serialized here.
    if async_runner then
        async_runner(widget, task, done)
        return
    end
    local Trapper = require("ui/trapper")
    Trapper:wrap(function()
        local results = table.pack(Trapper:dismissableRunInSubprocess(task, widget))
        if not results[1] then
            done(false)
            return
        end
        done(true, unpack(results, 2, results.n))
    end)
end

function UI._setAsyncRunnerForTests(runner)
    async_runner = runner
end

local function release_text(release)
    local notes = release.notes ~= "" and release.notes or _("No release notes were provided.")
    local metadata = T(_("Installed version: %1\nAvailable version: %2\nReleased: %3\nDownload size: %4"),
        release.installed, release.tag, release.published_at, Release.size_label(release.size))
    return RichText.document(
        '<p style="' .. RichText.META_STYLE .. '">' .. RichText.paragraph(metadata) .. "</p>"
        .. RichText.heading(_("What's new"))
        .. "<p>" .. RichText.paragraph(notes) .. "</p>")
end

local function show_release(plugin, release)
    local viewer
    viewer = TextViewer:new{
        title = _("LexiRead update"),
        text = release_text(release),
        text_format = "html",
        buttons_table = {
            {
                { text = _("Download and install"), callback = function()
                    UIManager:close(viewer)
                    UI.install(plugin, release)
                end },
            },
            {
                { text = _("Later"), callback = function() UIManager:close(viewer) end },
            },
        },
        close_callback = function()
            if UI.release_viewer == viewer then UI.release_viewer = nil end
        end,
    }
    UI.release_viewer = viewer
    UIManager:show(viewer)
end

local function check_result(plugin, code, headers, body, quiet)
    if code == 304 then
        body = plugin:database():getSetting("update_cache") or ""
        if body == "" then
            if not quiet then notify(plugin, _("The update server returned no cached release data.")) end
            return
        end
    elseif code == 403 or code == 429 then
        if not quiet then
            notify(plugin, Net.rate_limited(code, headers, body)
                and _("GitHub's update check limit was reached. Try again later.")
                or _("GitHub refused the update check."))
        end
        return
    elseif code ~= 200 then
        if not quiet then notify(plugin, T(_("The update check failed (HTTP %1)."), tostring(code or "?"))) end
        return
    end

    local release, err = Release.from_github(body, plugin.version)
    if not release then
        if not quiet then notify(plugin, err) end
        return
    end
    local store = plugin:database()
    if code == 200 then
        store:setSetting("update_etag", headers and headers.etag or "")
        store:setSetting("update_cache", body)
    end
    store:setSetting("update_last_check", os.time())
    if release.status ~= "update" then
        if not quiet then notify(plugin, T(_("LexiRead is up to date (version %1)."), plugin.version)) end
        return
    end
    if quiet then
        notify(plugin, T(_("LexiRead %1 is available."), release.tag), 5)
    else
        show_release(plugin, release)
    end
end

function UI.check(plugin, quiet)
    if busy then
        if not quiet then notify(plugin, _("An update check is already running.")) end
        return
    end
    if not plugin.version or not Version.valid(plugin.version) then
        if not quiet then notify(plugin, _("The installed LexiRead version is unknown.")) end
        return
    end
    if not require("ui/network/manager"):isOnline() then
        if not quiet then notify(plugin, _("Connect KOReader to the internet, then check for updates again.")) end
        return
    end
    local store = plugin:database()
    local options = { etag = store:getSetting("update_etag"), user_agent = user_agent(plugin) }
    busy = true
    local widget
    if not quiet then widget = progress(_("Checking for updates…")) end
    async_network(widget, function()
        return Net.request(API_URL, options)
    end, function(completed, code, headers, body)
        close_progress(widget)
        busy = false
        if not completed then
            if not quiet then notify(plugin, _("Update check cancelled.")) end
        elseif not code then
            logger.warn("LexiRead update check:", body)
            if not quiet then notify(plugin, _("Could not reach GitHub. Check your connection and try again.")) end
        else
            check_result(plugin, code, headers, body, quiet)
        end
    end)
    return true
end

local function backup_database(plugin, tag, now)
    local path = DataStorage:getSettingsDir() .. "/lexiread.sqlite3"
    if lfs.attributes(path, "mode") ~= "file" then return true end
    local safe_tag = tostring(tag):gsub("[^%w%._-]", "_")
    local backup = path .. ".backup-" .. safe_tag .. "-" .. tostring(now)
    local ok, err = plugin:database():backup(backup)
    if not ok then return false, err or _("The vocabulary database could not be backed up.") end
    return true, backup
end

local function cleanup_backups(directory, prefix, keep)
    local entries = {}
    for name in lfs.dir(directory) do
        if name:sub(1, #prefix) == prefix then
            local path = directory .. "/" .. name
            local modified = lfs.attributes(path, "modification") or 0
            entries[#entries + 1] = { path = path, modified = modified }
        end
    end
    table.sort(entries, function(a, b) return a.modified > b.modified end)
    for index = keep + 1, #entries do pcall(os.remove, entries[index].path) end
end

function UI.install(plugin, release)
    local root = plugin.plugin_root
    if not root or lfs.attributes(root, "mode") ~= "directory" then
        notify(plugin, _("LexiRead cannot identify its installed plugin directory. Update refused."), 6)
        return
    end
    local now = os.time()
    local temp_root = DataStorage:getSettingsDir() .. "/lexiread-update"
    util.makePath(temp_root)
    local zip_path = temp_root .. "/lexiread.koplugin.zip"
    local staging = Install.unique_path(root, "update", now)
    local backup = Install.unique_path(root, "backup", now)
    local widget = progress(T(_("Downloading update (%1)..."), Release.size_label(release.size)))
    async_network(widget, function()
        return Net.download(release.zip_url, zip_path, { user_agent = user_agent(plugin) })
    end, function(completed, ok, err)
        close_progress(widget)
        if not completed then
            os.remove(zip_path)
            notify(plugin, _("Update download cancelled."))
            return
        end
        if not ok then
            os.remove(zip_path)
            notify(plugin, T(_("Download failed. %1"), err or ""), 6)
            return
        end
        widget = progress(_("Verifying update..."))
        async_network(widget, function()
            return Net.request(release.checksum_url, { user_agent = user_agent(plugin) })
        end, function(checksum_completed, code, _headers, checksum_body)
            close_progress(widget)
            if not checksum_completed then
                os.remove(zip_path)
                notify(plugin, _("Update verification cancelled."))
                return
            end
            if code ~= 200 then
                os.remove(zip_path)
                notify(plugin, T(_("Checksum download failed (HTTP %1)."), tostring(code or "?")), 6)
                return
            end
            local checksum = Package.parse_checksum(checksum_body or "")
            if not checksum then
                os.remove(zip_path)
                notify(plugin, _("The release checksum is malformed."), 6)
                return
            end
            local verified, verify_err = Package.verify_checksum(zip_path, checksum, sha2)
            if not verified then
                os.remove(zip_path)
                notify(plugin, verify_err or _("The update checksum did not match."), 6)
                return
            end
            UI.installVerified(plugin, release, zip_path, staging, backup, now)
        end)
    end)
end

function UI.installVerified(plugin, release, zip_path, staging, backup, now, deps)
    deps = deps or {}
    local root = plugin.plugin_root
    local reader = deps.reader or Archiver.Reader:new()
    if not reader:open(zip_path) then
        os.remove(zip_path)
        notify(plugin, _("The downloaded update archive could not be opened."), 6)
        return
    end
    local manifest, manifest_err = (deps.inspect or Package.inspect)(reader, release.tag)
    if not manifest then
        reader:close()
        os.remove(zip_path)
        notify(plugin, manifest_err or _("The update archive is invalid."), 6)
        return
    end

    if lfs.attributes(staging, "mode") then Install.cleanup(staging) end
    util.makePath(staging)
    local extracted, extract_err = (deps.extract or Package.extract)(reader, manifest, staging, util.makePath)
    reader:close()
    os.remove(zip_path)
    if not extracted or lfs.attributes(staging .. "/main.lua", "mode") ~= "file" then
        Install.cleanup(staging)
        notify(plugin, extract_err or _("The update could not be extracted."), 6)
        return
    end

    local db_ok, db_backup = (deps.backup_database or backup_database)(plugin, release.tag, now)
    if not db_ok then
        Install.cleanup(staging)
        notify(plugin, db_backup, 6)
        return
    end

    local widget = progress(_("Installing update..."))
    local replaced, replace_err = (deps.replace or Install.replace)(root, staging, backup)
    close_progress(widget)
    if not replaced then
        Install.cleanup(staging)
        notify(plugin, replace_err or _("The update could not be installed."), 6)
        return
    end

    local store = plugin:database()
    store:setSetting("update_pending_version", release.tag)
    store:setSetting("update_backup", backup)
    store:setSetting("update_last_check", now)
    if db_backup and not deps.skip_cleanup then
        cleanup_backups(DataStorage:getSettingsDir(), "lexiread.sqlite3.backup-", 2)
    end
    if deps.show_restart then deps.show_restart(plugin, release) else UI.show_restart(plugin, release) end
end

function UI.show_restart(plugin, release)
    local viewer
    local message = T(_("LexiRead %1 is installed.\n\nRestart KOReader to use the new version. Your vocabulary, history, review schedule and settings are unchanged."), release.tag)
    viewer = TextViewer:new{
        title = _("Update installed"),
        text = RichText.document("<p>" .. RichText.paragraph(message) .. "</p>"),
        text_format = "html",
        buttons_table = {
            {
                { text = _("Restart now"), callback = function()
                    UIManager:close(viewer)
                    local Device = require("device")
                    if Device:canRestart() then
                        UIManager:restartKOReader()
                    else
                        UIManager:quit()
                    end
                end },
            },
            {
                { text = _("Restart later"), callback = function()
                    UIManager:close(viewer)
                    notify(plugin, _("The update will be used after you restart KOReader."), 4)
                end },
            },
        },
        close_callback = function()
            if UI.restart_viewer == viewer then UI.restart_viewer = nil end
        end,
    }
    UI.restart_viewer = viewer
    UIManager:show(viewer)
end

function UI.startup(plugin)
    local store = plugin:database()
    local pending = store:getSetting("update_pending_version")
    if not pending or pending == "" then return end
    if Version.is_same(plugin.version, pending) then
        local backup = store:getSetting("update_backup")
        if backup and backup ~= "" then Install.cleanup(backup) end
        store:setSetting("update_pending_version", "")
        store:setSetting("update_backup", "")
    else
        notify(plugin, T(_("LexiRead %1 is installed. Restart KOReader to use it."), pending), 5)
    end
end

function UI.maybe_auto(plugin)
    local store = plugin:database()
    if store:getSetting("update_auto_check") ~= 1 then return end
    local last = math.max(tonumber(store:getSetting("update_last_check")) or 0,
        tonumber(store:getSetting("update_last_auto_attempt")) or 0)
    if os.time() - last < CHECK_INTERVAL then return end
    if UI.check(plugin, true) then store:setSetting("update_last_auto_attempt", os.time()) end
end

function UI.aboutMenu(plugin)
    return {
        { text = T(_("Installed version: %1"), plugin.version or _("Unknown")), enabled = false, separator = true },
        { text = _("Check for updates"), callback = function()
            plugin:run(function() UI.check(plugin) end, true)
        end },
        {
            text = _("Check on book open (once a day)"),
            help_text = _("When online, checks once per day. Shows a notice if an update exists; never downloads or installs without asking."),
            keep_open = true,
            checked_func = function() return plugin:setting("update_auto_check", 0) == 1 end,
            callback = function()
                plugin:changeSetting("update_auto_check", plugin:setting("update_auto_check", 0) == 1 and 0 or 1)
            end,
        },
    }
end

return UI
