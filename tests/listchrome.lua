local saved = package.loaded["lexiread/listchrome"]
package.loaded["lexiread/listchrome"] = nil
local ListChrome = require("lexiread/listchrome")

local function button()
    return {
        hidden = false,
        hide = function(self) self.hidden = true end,
        show = function(self) self.hidden = false end,
        setText = function(self, text) self.text = text end,
    }
end

local menu = {
    page_num = 1,
    page_info = true,
    page_info_first_chev = button(),
    page_info_left_chev = button(),
    page_info_right_chev = button(),
    page_info_last_chev = button(),
    page_info_text = button(),
}
function menu:updateItems()
    for _, key in ipairs({ "page_info_first_chev", "page_info_left_chev",
        "page_info_right_chev", "page_info_last_chev" }) do
        self[key]:show()
    end
    self.page_info_text:setText("Page 1 of 1")
end

ListChrome.hideSinglePagePager(menu)
for _, key in ipairs({ "page_info_first_chev", "page_info_left_chev",
    "page_info_right_chev", "page_info_last_chev" }) do
    assert(menu[key].hidden, key .. " must be hidden on a single page")
end
assert(menu.page_info_text.text == "", "Single-page pager text must be hidden")

menu.page_num = 2
menu:updateItems()
assert(not menu.page_info_right_chev.hidden, "A real second page must keep the native pager")
assert(menu.page_info_text.text == "Page 1 of 1", "The wrapped update must preserve native page text")

menu.page_num = 1
menu:updateItems()
assert(menu.page_info_right_chev.hidden, "Returning to one page must hide dead chrome again")

package.loaded["lexiread/listchrome"] = saved
print("List chrome tests passed")