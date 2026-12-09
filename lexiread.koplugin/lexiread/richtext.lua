local util = require("util")

local RichText = {}

RichText.BODY_STYLE = "font-family: serif; line-height: 1.5"
RichText.META_STYLE = "font-family: sans-serif; font-size: 0.85em; line-height: 1.35"
RichText.HEADING_STYLE = "font-family: sans-serif; font-size: 1.05em; font-weight: bold; line-height: 1.25"

function RichText.escape(text)
    return util.htmlEscape(tostring(text or ""))
end

function RichText.paragraph(text)
    return RichText.escape(text):gsub("\n", "<br/>")
end

function RichText.document(body)
    return '<div style="' .. RichText.BODY_STYLE .. '">' .. body .. "</div>"
end

function RichText.heading(text)
    return '<h2 style="' .. RichText.HEADING_STYLE .. '; margin: 0 0 0.35em">'
        .. RichText.escape(text) .. "</h2>"
end

function RichText.meta(text)
    return '<p style="' .. RichText.META_STYLE .. '; margin: 0 0 0.8em">'
        .. RichText.escape(text) .. "</p>"
end

function RichText.context(text)
    return '<blockquote style="font-style: italic; border-left: 2px solid #777;'
        .. ' padding-left: 0.75em; margin: 0 0 1em">' .. RichText.paragraph(text)
        .. "</blockquote>"
end

return RichText