local saved = package.loaded["lexiread/richtext"]
package.loaded["lexiread/richtext"] = nil
local RichText = require("lexiread/richtext")

local escaped = RichText.escape('<script>alert("x")</script> & more')
assert(escaped:find("&lt;script&gt;", 1, true) and escaped:find("&amp; more", 1, true), escaped)
assert(not escaped:find("<script>", 1, true), "Raw tags must never reach the HTML renderer")
assert(RichText.paragraph("first\nsecond") == "first<br/>second")
assert(RichText.document("<p>body</p>"):find("font-family: serif", 1, true))
local heading = RichText.heading("Reading <context>")
assert(heading:find("<h2", 1, true) and heading:find("Reading &lt;context&gt;", 1, true))
assert(not heading:find("Reading <context>", 1, true), "Headings must escape caller text")
local context = RichText.context("A <quoted> sentence.")
assert(context:find("<blockquote", 1, true) and context:find("A &lt;quoted&gt; sentence.", 1, true))
assert(not context:find("<quoted>", 1, true), "Reading context must not allow raw markup")
assert(RichText.meta("Dictionary: en-en"):find("font-family: sans-serif", 1, true))

package.loaded["lexiread/richtext"] = saved
print("Rich text tests passed")