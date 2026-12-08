# LexiRead redesign: reading help without configuration noise

## Context and constraints

LexiRead runs inside KOReader on small monochrome E Ink readers. It must stay inside native widgets, avoid color-only meaning, keep refreshes purposeful, and never make the reading page compete with the plugin. The first implementation proved the reading loop; the audit found the surrounding surfaces behaving like configuration tools.

Inputs used: independent design/IA, heuristic/cognitive, state/failure/accessibility, and KOReader plugin audits; `design-critique`, `information-architecture`, `heuristic-eval`, `cognitive-walkthrough`, `vocabulary-audit`, `state-model`, `failure-path-audit`, `consistency-audit`, `accessibility-review`, `ux-copy`, `frontend-design`, and `koplugin-skill`. The detailed artifacts are in `docs/hci/`.

## Product direction

**Reading help should be legible at the point of use and recoverable everywhere else.** The redesign makes four moves:

1. Show state before asking for configuration: due reviews, vocabulary size, dictionary setup, and the Word Wise on/off state.
2. Use one vocabulary for the word lifecycle: **Learning / Known / Hidden**, with one action per transition.
3. Collapse the word journey into one sheet: page → popup → profile, not page → popup → profile → timeline over a dead popup.
4. Make Review a session with a beginning, middle and end; make reports read-only; make empty states point to the next action.

## Information architecture

```
LexiRead
├── Review                     [2 due]        due-card session
├── My words                   [12]           vocabulary library
├── This book's lookups        [Open a book]  contextual report
├── Word Wise                  [On/Off/Set up]
│   ├── Show Word Wise
│   ├── Hint dictionary        [en-en / Choose]
│   ├── Show hints
│   ├── Hint position          [Above/Below]
│   ├── Minimum lookups        [3]
│   ├── Mark words I've looked up
│   ├── Mark style             [Underline/Dotted/Gray]
│   └── Start helping again after a lookup
└── History and data
    ├── Import KOReader history / KOReader history imported
    └── Build hints from earlier lookups
```

Content comes first; settings are grouped under Word Wise and History and data. The old "Reading assistance" and "Dictionaries and history" groups are gone. The dictionary is owned by Word Wise because it determines whether hints and cards can exist.

## Screen decisions

### Reading page

- Keep the hint adjacent to the word, in the leading, with a word-boundary fit and space-first drop.
- Increase hint faces to 16/14/12 and allow up to 75% of the line box; dark pages use light ink and `lightenRect` for gray marks.
- Keep the product rule: a deliberate hint or marked-word tap is a lookup; automatic hints, paging and review are not.
- The popup's LexiRead rows are **I already know this word** and **Word profile · N lookups**. Renaming the second row makes navigation—not a statistic—the label.
- Marking known now closes the popup and shows a timed explanation of the global effect and how to reverse it. The profile closes the popup before opening, so no inert native controls remain behind a modal.

### Word profile

- One modal sheet over the page, not over a dead dictionary popup.
- Header: word, `N lookups · M books`, `Status: Learning/Known/Hidden`, hint source or a missing-source explanation, last/first lookup (first omitted when equal).
- Actions: `Lookup history` full width, `Mark as known` / `Start helping again` full width, then `Hide this word` / `Show this word again` with `Close`.
- Hiding asks for confirmation and explains that hints and cards stop until the word is shown again.

### My words

- Title **My words**; options `Search`, `Show`, `Sort`.
- Rows carry `N · Learning|Known|Hidden`, so status is visible without opening each word.
- No words: **No words yet** + “Look up a word while reading. It will appear here.”
- No match: **No words match this view** + **Clear search and filters**.
- Data pages align with the native Menu page (10 rows + 5 chrome rows) so the old double pagination is gone.
- Search Cancel has `id="close"` so hardware Back closes the dialog.

### Review

- Title carries progress: `Review · 1 of 7`.
- Front card shows the word; **Show meaning** reveals the first gloss, source and one reading-context sentence.
- Grade buttons preview the scheduled interval: `Again · 10m`, `Hard · 2d`, `Good · 6d`, `Easy · 15d`.
- A 350 ms guard after reveal prevents the reveal button's position from becoming an accidental grade.
- Empty states are distinct: no dictionary, no cards yet, nothing due today. Session completion is a timed `Review complete — N cards.` message, not “No cards are due.”

### This book

- Read-only report: counts and chapter rows are `select_enabled = false`, bold section headings are not focusable, and keyboard shortcut glyphs are disabled for this menu.
- Empty: **No lookups in this book yet** + “Hold a word while reading to look it up.”
- Repeated words stay actionable and reopen the profile; changing status refreshes the report.
- Imported-history reconciliation rows use plain language and appear only when non-zero.

### History and data

- `Import KOReader history` becomes `KOReader history imported` and disabled once the one-time import is recorded.
- `Build hints from earlier lookups` remains document-only.

## Visual and interaction language

- Native `TouchMenu`, `Menu`, `ButtonDialog`, `TextViewer`, `InputDialog`, `InfoMessage`; no custom chrome outside the page overlay.
- Monochrome hierarchy by bold, rules, spacing and alignment; status is always text, never color.
- No animation; dismiss/confirm feedback uses short `InfoMessage` timeouts.
- Touch targets are full-width where an action changes global state; destructive Hide is confirmed.
- All user strings go through gettext; plural forms use `ngettext`.

## Implementation map

| Concern | Files |
| --- | --- |
| Menu model and labels | `lexiread/navigation.lua`, `main.lua` |
| Shared review day/limit | `lexiread/schedule.lua` |
| Profile, library, timeline | `lexiread/library.lua` |
| Review session | `lexiread/review.lua` |
| Book report | `lexiread/bookstats.lua` |
| Counts and empty-state data | `lexiread/store.lua` |
| Hint ink and sizing | `lexiread/overlay.lua` |
| Popup feedback and one-sheet flow | `main.lua` |

## Verification

- Unit/UI model suites: tracker, overlay, store, fsrs, definitions, compat, navigation, library, review, bookstats.
- Native probes: stock, ZenOS, SimpleUI; fixture and real `en-en`; both hint positions, profile, timeline, This book, My words, Review/grade.
- Real books: Alice in Wonderland and Sherlock Holmes, 20 words × 3 dictionaries + 9 inflected forms, plus native real-book probes on all three profiles.
- Deferred: E Ink contrast/ghosting, physical touch targets, page-turn behavior next to marked words, hardware-key navigation in `TextViewer`, and actual reader performance.
