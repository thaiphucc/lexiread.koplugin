-- Observation-only adapter; it never changes a rendered hint.
local Tokens = require("lexiread/wsd/tokens")
local Policy = require("lexiread/wsd/policy")
local Idf = require("lexiread/wsd_idf")
local Adapter = {}

function Adapter.create(method, thresholds)
    local scorer
    if method == "weighted_lesk" then
        scorer = require("lexiread/wsd/weighted")
    elseif method == "tfidf_cosine" then
        scorer = require("lexiread/wsd/cosine")
    else
        error("Unsupported native candidate: " .. tostring(method))
    end
    local contexts = setmetatable({}, { __mode = "k" })
    return function(entry, prepared, config)
        local by_key = contexts[prepared]
        if not by_key then
            by_key = {}
            contexts[prepared] = by_key
        end
        local key = entry.key .. "\0" .. tostring(config.window_tokens or 10) .. "\0" .. tostring(config.surface or "")
        local content = by_key[key]
        if not content then
            content = Tokens.content(prepared, entry.key, config)
            by_key[key] = content
        end
        local raw = scorer.score(content, entry, Idf)
        if raw.status ~= "scored" then
            raw.fallback_reason = raw.status
            return raw
        end
        local result = Policy.select(raw.ranking, thresholds)
        result.scores = raw.scores
        result.context_tokens = raw.context_tokens
        result.window_text = prepared.window_text
        result.window_bytes = prepared.window_text and #prepared.window_text or 0
        result.truncated = prepared.truncated
        return result
    end
end

return Adapter
