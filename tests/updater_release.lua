local Release = require("lexiread/update/release")

local function body(fields)
    local json = require("json")
    return json.encode(fields)
end

local base = {
    tag_name = "v0.6.1", draft = false, prerelease = false,
    published_at = "2026-12-09T00:00:00Z", body = "Release notes",
    assets = {
        { name = "lexiread.koplugin.zip", size = 2048,
          browser_download_url = "https://github.com/thaiphucc/lexiread.koplugin/releases/download/v0.6.1/lexiread.koplugin.zip" },
        { name = "lexiread.koplugin.zip.sha256", size = 80,
          browser_download_url = "https://github.com/thaiphucc/lexiread.koplugin/releases/download/v0.6.1/lexiread.koplugin.zip.sha256" },
    },
}

local result = assert(Release.from_github(body(base), "0.4.0"))
assert(result.status == "update" and result.version.major == 0 and result.version.minor == 6)
assert(result.size == 2048 and result.notes == "Release notes")
assert(Release.size_label(2048) == "2 KB")

local same = Release.from_github(body(base), "0.6.1")
assert(same.status == "current")
local older = Release.from_github(body(base), "0.7.0")
assert(older.status == "older")

local draft = {}
for k, v in pairs(base) do draft[k] = v end
draft.draft = true
assert(not Release.from_github(body(draft), "0.4.0"))

local prerelease = {}
for k, v in pairs(base) do prerelease[k] = v end
prerelease.prerelease = true
assert(not Release.from_github(body(prerelease), "0.4.0"))

local missing = {}
for k, v in pairs(base) do missing[k] = v end
missing.assets = { base.assets[1] }
assert(not Release.from_github(body(missing), "0.4.0"))
assert(Release.from_github(body(missing), "0.6.1").status == "current", "A current release needs no download assets")

local untrusted = {}
for k, v in pairs(base) do untrusted[k] = v end
untrusted.assets = {
    { name = "lexiread.koplugin.zip", browser_download_url = "https://example.com/x.zip" },
    base.assets[2],
}
assert(not Release.from_github(body(untrusted), "0.4.0"))
assert(not Release.from_github("not json", "0.4.0"))
print("Updater release tests passed")
