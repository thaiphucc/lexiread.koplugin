local Version = require("lexiread/version")
local _ = require("gettext")

local Package = {}
Package.ROOT = "lexiread.koplugin"
Package.REQUIRED = {
    "lexiread.koplugin/main.lua",
    "lexiread.koplugin/_meta.lua",
    "lexiread.koplugin/LICENSE",
    "lexiread.koplugin/lexiread-hints.db",
    "lexiread.koplugin/lexiread-word-labels.db",
    "lexiread.koplugin/HINTS-LICENSE.md",
    "lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md",
    "lexiread.koplugin/lexiread/store.lua",
    "lexiread.koplugin/lexiread/overlay.lua",
    "lexiread.koplugin/lexiread/library.lua",
    "lexiread.koplugin/lexiread/hints.lua",
    "lexiread.koplugin/lexiread/hint_quality.lua",
    "lexiread.koplugin/lexiread/listchrome.lua",
    "lexiread.koplugin/lexiread/listheader.lua",
    "lexiread.koplugin/lexiread/word_labels.lua",
    "lexiread.koplugin/lexiread/words.lua",
    "lexiread.koplugin/lexiread/auto_hints.lua",
    "lexiread.koplugin/lexiread/hint_selection.lua",
    "lexiread.koplugin/lexiread/richtext.lua",
    -- Compatibility floor for future archives inspected by this updater.
    -- Release checks keep this floor aligned with the current source tree.
    "lexiread.koplugin/lexiread/bookstats.lua",
    "lexiread.koplugin/lexiread/compat.lua",
    "lexiread.koplugin/lexiread/context.lua",
    "lexiread.koplugin/lexiread/definitions.lua",
    "lexiread.koplugin/lexiread/wsd.lua",
    "lexiread.koplugin/lexiread/fsrs.lua",
    "lexiread.koplugin/lexiread/help.lua",
    "lexiread.koplugin/lexiread/history.lua",
    "lexiread.koplugin/lexiread/hub.lua",
    "lexiread.koplugin/lexiread/jump.lua",
    "lexiread.koplugin/lexiread/lookup.lua",
    "lexiread.koplugin/lexiread/lookuplist.lua",
    "lexiread.koplugin/lexiread/navigation.lua",
    "lexiread.koplugin/lexiread/review.lua",
    "lexiread.koplugin/lexiread/schedule.lua",
    "lexiread.koplugin/lexiread/update/install.lua",
    "lexiread.koplugin/lexiread/update/net.lua",
    "lexiread.koplugin/lexiread/update/package.lua",
    "lexiread.koplugin/lexiread/update/release.lua",
    "lexiread.koplugin/lexiread/update/ui.lua",
    "lexiread.koplugin/lexiread/version.lua",
}

local function safe_path(path)
    if type(path) ~= "string" or path == "" then return false end
    if path:sub(1, 1) == "/" or path:find("\\", 1, true) then return false end
    if path:find("//", 1, true) then return false end
    for part in path:gmatch("[^/]+") do
        if part == "." or part == ".." or part:find(":", 1, true) then return false end
    end
    return true
end

function Package.parse_checksum(text)
    local hash = type(text) == "string" and text:match("^%s*([0-9a-fA-F]+)") or nil
    if not hash or #hash ~= 64 then return nil end
    return hash:lower()
end

function Package.sha256_file(path, sha2)
    local file, err = io.open(path, "rb")
    if not file then return nil, err end
    local content = file:read("*a")
    file:close()
    return sha2.sha256(content)
end

function Package.verify_checksum(path, expected, sha2)
    local actual, err = Package.sha256_file(path, sha2)
    if not actual then return false, err end
    if not expected or actual:lower() ~= expected:lower() then
        return false, _("The downloaded file checksum does not match.")
    end
    return true, actual
end

local function inspect_entries(reader, expected_version)
    local entries, seen = {}, {}
    for entry in reader:iterate() do
        local path = entry.path
        if not safe_path(path) then return nil, _("The archive contains an unsafe path.") end
        if seen[path] then return nil, _("The archive contains duplicate paths.") end
        seen[path] = true
        if entry.mode == "directory" then
            if path ~= Package.ROOT .. "/" and path:sub(1, #Package.ROOT + 1) ~= Package.ROOT .. "/" then
                return nil, _("The archive has an unexpected root.")
            end
        elseif entry.mode ~= "file" then
            return nil, _("The archive contains an unsupported entry type.")
        else
            if path ~= Package.ROOT and path:sub(1, #Package.ROOT + 1) ~= Package.ROOT .. "/" then
                return nil, _("The archive has an unexpected root.")
            end
            local relative = path:sub(#Package.ROOT + 2)
            if relative == "" then return nil, _("The archive has an unexpected root.") end
            local license_file = relative == "LICENSE" or relative == "HINTS-LICENSE.md"
                or relative:match("^lexiread/reference%-licenses/[%w%._%-]+$")
            if not (relative:match("%.lua$") or relative:match("%.db$") or license_file) then
                return nil, _("The archive contains an unexpected file type.")
            end
            entries[#entries + 1] = { path = path, relative = relative, index = entry.index }
        end
    end
    local by_path = {}
    for entry_index, entry in ipairs(entries) do by_path[entry.path] = entry end
    for required_index, required in ipairs(Package.REQUIRED) do
        if not by_path[required] then
            return nil, _("The archive is missing a required plugin file.")
        end
    end
    local meta = reader:extractToMemory(Package.ROOT .. "/_meta.lua")
    local version = type(meta) == "string" and meta:match('version%s*=%s*["\']([^"\']+)["\']') or nil
    local parsed = Version.parse(version)
    if not parsed then return nil, _("The archive has an invalid plugin version.") end
    if expected_version and not Version.is_same(version, expected_version) then
        return nil, _("The archive version does not match the release.")
    end
    return { root = Package.ROOT, version = parsed, files = entries }
end

function Package.inspect(reader, expected_version)
    if not reader then return nil, _("No archive was opened.") end
    local ok, result, reason = pcall(inspect_entries, reader, expected_version)
    if not ok then return nil, tostring(result) end
    return result, reason
end

function Package.extract(reader, manifest, destination, make_path)
    if not reader or not manifest then return false, _("No verified archive was supplied.") end
    -- Re-open the archive index so extraction also works when the caller used a
    -- fresh reader after validation.
    if reader.iterate then for _ in reader:iterate() do end end
    make_path = make_path or require("util").makePath
    for entry_index, entry in ipairs(manifest.files) do
        local path = destination .. "/" .. entry.relative
        local dir = path:match("^(.*)/")
        if dir then
            local ok = make_path(dir)
            if not ok then return false, _("Could not create the staging directory.") end
        end
        local ok, err = reader:extractToPath(entry.index, path)
        if not ok then return false, err or _("Could not extract the update.") end
    end
    return true
end

return Package
