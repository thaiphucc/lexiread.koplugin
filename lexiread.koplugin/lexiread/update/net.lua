local logger = require("logger")
local _ = require("gettext")

local Net = {}

local REDIRECTS = { [301] = true, [302] = true, [303] = true, [307] = true, [308] = true }
local REDIRECT_HOSTS = {
    ["github.com"] = true,
    ["release-assets.githubusercontent.com"] = true,
    ["objects.githubusercontent.com"] = true,
    ["github-releases.githubusercontent.com"] = true,
}

local function safe_redirect(url)
    if type(url) ~= "string" then return false end
    local host = url:match("^https://([^/]+)")
    if not host then return false end
    host = host:gsub(":443$", ""):lower()
    return REDIRECT_HOSTS[host] == true
end

local function transport(opts)
    opts = opts or {}
    return opts.http or opts.https or require("ssl.https"), opts.socketutil or require("socketutil")
end

local function headers_for(opts)
    local headers = {
        ["Accept"] = "application/vnd.github+json",
        ["User-Agent"] = opts.user_agent or "LexiRead/0.4 (KOReader)",
    }
    if opts.etag and opts.etag ~= "" then headers["If-None-Match"] = opts.etag end
    for key, value in pairs(opts.headers or {}) do headers[key] = value end
    return headers
end

local function header(headers, name)
    if type(headers) ~= "table" then return nil end
    local wanted = name:lower()
    for key, value in pairs(headers) do
        if type(key) == "string" and key:lower() == wanted then return value end
    end
end

-- LuaSec rejects a `redirect` option and LuaSocket does not follow cross-host
-- HTTPS redirects. Perform the loop here, but only over HTTPS.
local function perform(url, opts, sink)
    local http, socketutil = transport(opts)
    socketutil:set_timeout(opts.block_timeout or socketutil.LARGE_BLOCK_TIMEOUT,
        opts.total_timeout or socketutil.LARGE_TOTAL_TIMEOUT)
    local request = {
        url = url,
        method = "GET",
        headers = headers_for(opts),
        sink = sink,
    }
    local ok, success, code, headers, status = pcall(http.request, request)
    pcall(socketutil.reset_timeout, socketutil)
    if not ok then return nil, nil, tostring(success) end
    if not success then return nil, headers or {}, status or tostring(code) end
    if type(code) ~= "number" then return nil, headers or {}, status or tostring(code) end
    return code, headers or {}, status
end

function Net.request(url, opts)
    opts = opts or {}
    if type(url) ~= "string" or not url:match("^https://") then
        return nil, {}, _("Only HTTPS update URLs are allowed.")
    end
    local current = url
    for redirect_count = 1, 5 do
        local body = {}
        local code, headers, err = perform(current, opts, function(chunk)
            body[#body + 1] = chunk
            return 1
        end)
        if not code then return nil, headers, err end
        local location = header(headers, "location")
        if REDIRECTS[code] and location then
            if not safe_redirect(location) then
                return nil, headers, _("The update server redirected to an untrusted URL.")
            end
            current = location
        else
            return code, headers, table.concat(body)
        end
    end
    return nil, {}, _("Too many update redirects.")
end

function Net.download(url, path, opts)
    opts = opts or {}
    if type(url) ~= "string" or not url:match("^https://") then
        return false, _("Only HTTPS update URLs are allowed.")
    end
    local http_opts = {
        user_agent = opts.user_agent,
        headers = { ["Accept"] = "application/zip, application/octet-stream" },
        block_timeout = opts.block_timeout,
        total_timeout = opts.total_timeout,
        http = opts.http,
        https = opts.https,
        socketutil = opts.socketutil,
    }
    local current = url
    for redirect_count = 1, 5 do
        local file, err = io.open(path, "wb")
        if not file then return false, err or _("Could not create the download file.") end
        local _, socketutil = transport(opts)
        local sink = opts.file_sink and opts.file_sink(file) or socketutil.file_sink(file)
        local code, headers, status = perform(current, http_opts, sink)
        pcall(file.close, file)
        if not code then
            os.remove(path)
            return false, status or _("Download failed.")
        end
        local location = header(headers, "location")
        if REDIRECTS[code] and location then
            os.remove(path)
            if not safe_redirect(location) then
                return false, _("The update server redirected to an untrusted URL.")
            end
            current = location
        elseif code == 200 and headers then
            return true
        else
            os.remove(path)
            return false, status or tostring(code)
        end
    end
    os.remove(path)
    return false, _("Too many update redirects.")
end

function Net.rate_limited(code, headers, body)
    if code == 429 then return true end
    if code ~= 403 then return false end
    headers = headers or {}
    return header(headers, "x-ratelimit-remaining") == "0"
        or header(headers, "retry-after") ~= nil
        or (body and body:lower():find("rate limit", 1, true) ~= nil)
end

return Net
