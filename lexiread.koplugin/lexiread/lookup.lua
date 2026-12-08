local Words = require("lexiread/words")
local logger = require("logger")

local Lookup = {}

local function tryContext(method, ...)
    local ok, result, following = pcall(method, ...)
    if ok then return result, following end
    logger.warn("LexiRead context:", result)
end

local function sentenceAround(text, word, title, chapter)
    text = Words.clean(text)
    for _, prefix in ipairs({ title, chapter }) do
        if prefix ~= "" and text:sub(1, #prefix) == prefix then
            text = Words.clean(text:sub(#prefix + 1))
        end
    end
    text = text:gsub("%s+([%.%!%?])", "%1")
    local key = Words.key(word)
    if key ~= "" then
        for sentence in text:gmatch("[^%.%!%?]+[%.%!%?]?") do
            local clean = Words.clean(sentence)
            if clean ~= "" and Words.key(clean):find(key, 1, true) then return clean end
        end
    end
    return text
end

local function fromBook(ui, now, cleaned, selection, highlight)
    local document = ui.document
    local props = ui.doc_props or {}
    local title = Words.clean(props.display_title or props.title)
    local chapter = ""
    if ui.toc and ui.toc.getTocTitleOfCurrentPage then
        chapter = Words.clean(tryContext(ui.toc.getTocTitleOfCurrentPage, ui.toc))
    end
    local excerpt = ""
    if type(selection.pos0) == "string" and type(selection.pos1) == "string"
        and document.extendXPointersToSentenceSegment then
        local sentence = tryContext(document.extendXPointersToSentenceSegment, document, selection.pos0, selection.pos1)
        if sentence then excerpt = sentenceAround(sentence.text, selection.text or cleaned, title, chapter) end
    end
    if excerpt == "" then
        local before, after
        if highlight and highlight.getSelectedWordContext then
            before, after = tryContext(highlight.getSelectedWordContext, highlight, 12)
        elseif document.getSelectedWordContext and selection.pos0 and selection.pos1 then
            before, after = tryContext(document.getSelectedWordContext, document,
                selection.text, 12, selection.pos0, selection.pos1, false)
        end
        if before or after then
            excerpt = sentenceAround(table.concat({ before or "", selection.text or cleaned, after or "" }, " "),
                selection.text or cleaned, title, chapter)
        end
    end

    local locator = selection.pos0
    if type(locator) == "table" and locator.page then locator = "page:" .. tostring(locator.page) end
    return {
        word = cleaned, time = now, path = type(document.file) == "string" and document.file or "",
        title = title, author = Words.clean(props.authors), chapter = chapter,
        excerpt = excerpt, locator = type(locator) == "string" and locator or "",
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
