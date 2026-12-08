local saved = {}
for name_index, name in ipairs({ "socket.http", "ssl.https", "socketutil", "lexiread/update/net" }) do
    saved[name] = package.loaded[name]
    package.loaded[name] = nil
end

local calls = {}
package.loaded["socketutil"] = {
    LARGE_BLOCK_TIMEOUT = 20, LARGE_TOTAL_TIMEOUT = 60,
    FILE_BLOCK_TIMEOUT = 30, FILE_TOTAL_TIMEOUT = 120,
    set_timeout = function(_, block, total) calls.timeout = { block, total } end,
    reset_timeout = function() calls.reset = (calls.reset or 0) + 1 end,
    table_sink = function(parts) return function(chunk) parts[#parts + 1] = chunk; return 1 end end,
    file_sink = function(file) return function(chunk) file:write(chunk); return 1 end end,
}
local response = { code = 200, headers = { ["etag"] = "abc", ["x-ratelimit-remaining"] = "9" }, body = '{"ok":true}' }
local fake_http = {
    request = function(request)
        calls.request = request
        request.sink(response.body)
        return 1, response.code, response.headers, "HTTP/1.1 200 OK"
    end,
}
package.loaded["socket.http"] = fake_http
local default_https
package.loaded["ssl.https"] = {
    request = function(request)
        default_https = true
        request.sink("https")
        return 1, 200, {}, "HTTP/1.1 200 OK"
    end,
}
local Net = require("lexiread/update/net")
assert(Net.request("https://example.com") == 200)
assert(default_https, "The default transport must be ssl.https")

local code, headers, body = Net.request("https://api.github.com/repos/thaiphucc/lexiread.koplugin/releases/latest", {
    http = fake_http, etag = "old", user_agent = "LexiRead/test",
})
assert(code == 200 and body == response.body and headers.etag == "abc", "code=" .. tostring(code) .. " body=" .. tostring(body) .. " etag=" .. tostring(headers and headers.etag))
assert(calls.request.headers["If-None-Match"] == "old")
assert(calls.request.headers["User-Agent"] == "LexiRead/test")
assert(calls.timeout[1] == 20 and calls.timeout[2] == 60 and calls.reset >= 1)
assert(Net.rate_limited(429, {}, ""))
assert(Net.rate_limited(403, { ["x-ratelimit-remaining"] = "0" }, ""))
assert(not Net.rate_limited(403, {}, "forbidden"))

local ok, err = Net.request("http://api.github.com")
assert(not ok and err)
local redirect_http = {
    request = function(request)
        if request.url == "https://example.com/start" then
            return 1, 302, { location = "https://release-assets.githubusercontent.com/final" }, "HTTP/1.1 302 Found"
        end
        request.sink("redirected")
        return 1, 200, {}, "HTTP/1.1 200 OK"
    end,
}
local redirected_body
local _, _, redirect_result = Net.request("https://example.com/start", { http = redirect_http })
assert(redirect_result == "redirected")
local redirected_file = os.tmpname()
assert(Net.download("https://example.com/start", redirected_file, { http = redirect_http }))
local rf = assert(io.open(redirected_file, "rb")); local downloaded = rf:read("*a"); rf:close(); os.remove(redirected_file)
assert(downloaded == "redirected")
local _, _, insecure = Net.request("https://example.com/start", {
    http = { request = function() return 1, 302, { location = "http://example.com/insecure" } end },
})
assert(insecure)
response.code = 304
response.body = ""
code, headers = Net.request("https://api.github.com/x", { http = fake_http })
assert(code == 304 and headers.etag == "abc")

local offline_http = { request = function() error("offline") end }
code, headers, err = Net.request("https://api.github.com/x", { http = offline_http })
assert(not code and tostring(err):find("offline", 1, true))

local path = os.tmpname()
local fake_http = {
    request = function(request)
        request.sink("zipbytes")
        return 1, 200, { ["content-type"] = "application/zip" }, "HTTP/1.1 200 OK"
    end,
}
assert(Net.download("https://github.com/thaiphucc/lexiread.koplugin/releases/download/v0.5.0/x.zip", path, { http = fake_http }))
local file = assert(io.open(path, "rb")); local content = file:read("*a"); file:close(); os.remove(path)
assert(content == "zipbytes")

for name, module in pairs(saved) do package.loaded[name] = module end
print("Updater net tests passed")
