local Words = require("lexiread/words")
local Context = require("lexiread/context")
local logger = require("logger")
local util = require("util")

local Lookup = {}

local function tryContext(method, ...)
    local ok, result, following = pcall(method, ...)
    if ok then return result, following end
    logger.warn("LexiRead context:", result)
end

local function targetByte(text, from, position)
    if not from or not position then return end
    local raw = text:sub(from, position - 1)
    local prefix = Words.clean(raw)
    if prefix ~= "" and raw:match("%s$") then prefix = prefix .. " " end
    prefix = prefix:gsub("%s+([%.!?])", "%1")
    return #prefix + 1
end

local function sentenceAround(text, word, title, chapter, position)
    text = Words.clean(text)
    for _, prefix in ipairs({ title, chapter }) do
        if prefix ~= "" and text:sub(1, #prefix) == prefix then
            local remaining = Words.clean(text:sub(#prefix + 1))
            if position then
                position = position - (#text - #remaining)
                if position < 1 then position = nil end
            end
            text = remaining
        end
    end
    local sentence, _, from = Context.sentence(text, word, position)
    return sentence, targetByte(text, position and from, position)
end

local function sentenceFromTextNode(document, position, word)
    if not document.getTextFromXPointer or type(position) ~= "string" then return end
    local offset = tonumber(position:match("%.(%d+)$"))
    if not offset then return end
    local node = tryContext(document.getTextFromXPointer, document, position)
    if type(node) ~= "string" then return end
    for byte in node:gmatch("()" .. util.UTF8_CHAR_PATTERN) do
        if offset == 0 then
            local sentence, complete, from = Context.sentence(node, word, byte)
            -- Text nodes split by inline formatting can start inside a
            -- sentence. In that case keep the context supplied by KOReader.
            if complete and (sentence:match("%a") or ""):match("%u")
                and Words.key(sentence):find(Words.key(word), 1, true) then
                return sentence, targetByte(node, from, byte)
            end
            return
        end
        offset = offset - 1
    end
end

local function fromBook(ui, now, cleaned, selection, highlight)
    local document = ui.document
    local props = ui.doc_props or {}
    local title = Words.clean(props.display_title or props.title)
    local chapter = ""
    if ui.toc and ui.toc.getTocTitleOfCurrentPage then
        chapter = Words.clean(tryContext(ui.toc.getTocTitleOfCurrentPage, ui.toc))
    end
    local excerpt, target_byte = sentenceFromTextNode(document, selection.pos0, selection.text or cleaned)
    excerpt = excerpt or ""
    if excerpt == "" and type(selection.pos0) == "string" and type(selection.pos1) == "string"
        and document.extendXPointersToSentenceSegment then
        local sentence = tryContext(document.extendXPointersToSentenceSegment, document, selection.pos0, selection.pos1)
        if sentence then excerpt = sentenceAround(sentence.text, selection.text or cleaned, title, chapter) end
    end
    if not Context.isComplete(excerpt) then
        local before, after
        if highlight and highlight.getSelectedWordContext then
            before, after = tryContext(highlight.getSelectedWordContext, highlight, 48)
        elseif document.getSelectedWordContext and selection.pos0 and selection.pos1 then
            before, after = tryContext(document.getSelectedWordContext, document,
                selection.text, 48, selection.pos0, selection.pos1, false)
        end
        if before or after then
            local word = Words.clean(selection.text or cleaned)
            local prefix = Words.clean(before)
            if prefix ~= "" then prefix = prefix .. " " end
            local expanded, expanded_target = sentenceAround(prefix .. word .. " " .. Words.clean(after),
                word, title, chapter, #prefix + 1)
            if Context.hasWord(expanded, word)
                and (excerpt == "" or Context.isComplete(expanded) or #expanded > #excerpt) then
                excerpt, target_byte = expanded, expanded_target
            end
        end
    end

    local locator = selection.pos0
    if type(locator) == "table" and locator.page then locator = "page:" .. tostring(locator.page) end
    return {
        word = cleaned, time = now, path = type(document.file) == "string" and document.file or "",
        title = title, author = Words.clean(props.authors), chapter = chapter,
        excerpt = excerpt, target_byte = target_byte,
        locator = type(locator) == "string" and locator or "",
    }
end

function Lookup.fromSelection(ui, dictionary, now, word, is_sane, highlight, close_callback)
    -- Dictionary navigation supplies a close callback or omits the reader selection.
    if not highlight or highlight ~= ui.highlight or close_callback or not highlight.selected_text then return end
    local cleaned = dictionary:cleanSelection(word, is_sane)
    if Words.key(cleaned) == "" then return end
    return fromBook(ui, now, cleaned, highlight.selected_text, highlight)
end

function Lookup.fromInline(ui, now, hit)
    local cleaned = Words.clean(hit.text)
    if Words.key(cleaned) == "" then return end
    return fromBook(ui, now, cleaned, hit)
end

return Lookup
