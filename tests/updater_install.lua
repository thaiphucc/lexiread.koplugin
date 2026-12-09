local lfs = require("libs/libkoreader-lfs")
local Install = require("lexiread/update/install")
local function tempdir()
    local path = os.tmpname()
    os.remove(path)
    assert(os.execute("mkdir -p '" .. path .. "'") == 0)
    return path
end
local function write(path, text)
    local file = assert(io.open(path, "wb")); file:write(text); file:close()
end

assert(Install.root_from_source("@/tmp/lexiread.koplugin/main.lua") == "/tmp/lexiread.koplugin")
assert(Install.root_from_source("not a source") == nil)

local root = tempdir()
local staging = tempdir()
local backup = root .. ".backup-test"
write(root .. "/main.lua", "old")
write(staging .. "/main.lua", "new")
assert(Install.replace(root, staging, backup))
local file = assert(io.open(root .. "/main.lua", "rb")); local value = file:read("*a"); file:close()
assert(value == "new")
assert(lfs.attributes(backup, "mode") == "directory")
Install.cleanup(backup)
os.execute("rm -rf '" .. root .. "' '" .. staging .. "'")

local root2 = tempdir()
write(root2 .. "/main.lua", "old")
local missing = root2 .. ".missing"
local backup2 = root2 .. ".backup-fail"
assert(not Install.replace(root2, missing, backup2))
local file2 = assert(io.open(root2 .. "/main.lua", "rb")); local value2 = file2:read("*a"); file2:close()
assert(value2 == "old")
os.execute("rm -rf '" .. root2 .. "'")

do
    local root3 = tempdir()
    local staging3 = tempdir()
    local backup3 = root3 .. ".backup-second"
    write(root3 .. "/main.lua", "old")
    write(staging3 .. "/main.lua", "new")
    local calls = 0
    local ok, err = Install.replace(root3, staging3, backup3, {
        attributes = lfs.attributes,
        rename = function(from, to)
            calls = calls + 1
            if calls == 2 then return nil, "injected second rename failure" end
            return os.rename(from, to)
        end,
    })
    assert(not ok and tostring(err):find("injected", 1, true))
    local restored = assert(io.open(root3 .. "/main.lua", "rb"))
    assert(restored:read("*a") == "old")
    restored:close()
    os.execute("rm -rf '" .. root3 .. "' '" .. staging3 .. "' '" .. backup3 .. "'")
end

do
    local root4 = tempdir()
    local staging4 = tempdir()
    local backup4 = root4 .. ".backup-rollback"
    write(root4 .. "/main.lua", "old")
    write(staging4 .. "/main.lua", "new")
    local calls = 0
    local ok, err = Install.replace(root4, staging4, backup4, {
        attributes = lfs.attributes,
        rename = function(from, to)
            calls = calls + 1
            if calls >= 2 then return nil, "injected rollback failure" end
            return os.rename(from, to)
        end,
    })
    assert(not ok and tostring(err):find("rollback also failed", 1, true))
    assert(lfs.attributes(backup4, "mode") == "directory")
    os.execute("rm -rf '" .. root4 .. "' '" .. staging4 .. "' '" .. backup4 .. "'")
end

local Store = require("lexiread/store")
local sqlite = require("lua-ljsqlite3/init")
local db = Store.open(sqlite, ":memory:", 1)
local dbpath = os.tmpname()
os.remove(dbpath)
assert(db:backup(dbpath))
assert(lfs.attributes(dbpath, "mode") == "file")
os.remove(dbpath)
db:close()

print("Updater install tests passed")
