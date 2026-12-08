# Jump back to reading context

LexiRead can return to the passage where a word was looked up. The feature uses the same offline data that already supports the word profile and Review; it does not send book paths, positions, or reading excerpts anywhere.

## Workflow

1. Open a word profile from the dictionary popup, My words, or This book.
2. Open **Lookup history**.
3. Review the dated, grouped entries. Each selectable entry shows the saved sentence and time.
4. Tap an entry to return to that location.

The history row is selectable only when both a book path and a locator are saved. Imported history without a locator stays visible but is not a navigation target.

## Navigation behavior

### The book is open

LexiRead asks KOReader to navigate to the stored XPointer with `onGotoXPointer`. For older records with a `page:N` locator, it validates the page number and uses `onGotoPage` instead. The profile and history sheets close before navigation.

### A different book is open

LexiRead first checks that the saved file exists. It then calls `ReaderUI:switchDocument(path, true, after_open_callback)`. The callback locates the new `ReaderUI` instance and navigates to the stored XPointer or page.

The previous book's position is left to KOReader's normal reading-state persistence.

### Missing or invalid data

- Missing book path: navigation is refused and a message is shown.
- Missing book file: navigation is refused and a message is shown.
- Empty or malformed locator: navigation is refused and a message is shown.
- Page number outside the current book: navigation is refused and a message is shown.
- XPointer that the document cannot resolve: navigation is refused and a message is shown.
- No `ReaderRolling` instance: navigation is refused and a message is shown.

LexiRead does not silently substitute the first page or a different book.

## Stored data

No schema migration was needed. `lookup_events` already stores `book_path`, `locator`, `chapter`, and `excerpt`. The timeline query now includes `book_path` alongside the existing locator and excerpt.

Some older records may contain a page-only locator or no locator. Older locators can become invalid after a book is replaced, re-flowed, or edited. In those cases the saved passage remains visible in the history, but navigation is declined rather than guessed.

## Native interfaces used

- `ReaderUI:switchDocument(path, seamless, after_open_callback)`
- `ReaderRolling:onGotoXPointer(xpointer)`
- `ReaderRolling:onGotoPage(page)`
- `document:getPageFromXPointer(xpointer)` for validation before an XPointer jump
- `libs/libkoreader-lfs` for file existence

The navigation code lives in `lexiread.koplugin/lexiread/jump.lua`; the history UI is in `lexiread.koplugin/lexiread/library.lua`.

## Verification

- Unit tests cover page and XPointer locators, invalid page, missing book, missing locator, same-book navigation, and different-book switching.
- The native stock probe opens a word profile, opens Lookup history, selects an entry, and confirms that the reader returns to the book.
- Physical E Ink page-turn behavior after a jump was not tested.
