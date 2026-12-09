local ListChrome = {}

-- A single-page native Menu still paints four disabled pager chevrons and
-- "Page 1 of 1". Hide that dead chrome after every update, but keep the
-- native pager as soon as the menu actually has another page.
function ListChrome.hideSinglePagePager(menu)
    if not (menu and menu.page_info and menu.updateItems) then return end
    if menu._lexiread_pager_wrapped then return end
    menu._lexiread_pager_wrapped = true
    local updateItems = menu.updateItems
    menu.updateItems = function(self, ...)
        updateItems(self, ...)
        if (self.page_num or 1) > 1 then return end
        if self.page_info_first_chev then self.page_info_first_chev:hide() end
        if self.page_info_left_chev then self.page_info_left_chev:hide() end
        if self.page_info_right_chev then self.page_info_right_chev:hide() end
        if self.page_info_last_chev then self.page_info_last_chev:hide() end
        if self.page_info_text then self.page_info_text:setText("") end
    end
    menu:updateItems()
end

return ListChrome