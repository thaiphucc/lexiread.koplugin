# Information architecture

Scope: native KOReader plugin, 600×800 E Ink baseline. Source of truth: `lexiread.koplugin/`, `docs/product.md`, and native probe screenshots.

## 1. Sitemap after the redesign

```
LexiRead (Tools → More tools)                         depth 3
├── Review [n due]                                    depth 4
│   ├── Card front → Show meaning → grades             depth 5
│   └── Empty: no dictionary / no cards / nothing due  depth 5
├── My words [n]                                      depth 4
│   ├── Search / Show / Sort                           depth 5
│   ├── Word row → Word profile                        depth 5
│   └── Empty / no match + Clear                       depth 5
├── This book's lookups                               depth 4
│   └── Repeated word → Word profile                   depth 5
├── Word Wise [On/Off/Set up]                         depth 4
│   ├── Hint dictionary → None + enabled dictionaries  depth 5
│   ├── Show Word Wise                                depth 5
│   ├── Show hints                                    depth 5
│   ├── Hint position → Above/Below                   depth 5
│   ├── Minimum lookups → 1/2/3/5/10                  depth 5
│   ├── Mark words I've looked up                     depth 5
│   ├── Mark style → Underline/Dotted/Gray            depth 5
│   └── Start helping again after a lookup            depth 5
└── History and data                                  depth 4
    ├── Import KOReader history / imported (disabled)  depth 5
    └── Build hints from earlier lookups               depth 5

Reading page
├── Word Wise hint / marked word → dictionary popup    depth 1
│   ├── I already know this word → toast + hidden      depth 2
│   └── Word profile · n lookups → profile sheet       depth 2
│       ├── Lookup history → grouped history           depth 3
│       ├── Mark as known / Start helping again        depth 3
│       └── Hide/Show this word + Close                depth 3
```

## 2. Navigation model

| Element | Type | Connects | Always visible |
| --- | --- | --- | --- |
| Reading-page hint/mark | in-page control | page → native dictionary popup | only when the word qualifies |
| Popup LexiRead rows | contextual actions | popup → state change or profile | only with popup open |
| Tools → LexiRead | global nav | any screen → Review, My words, stats, settings | yes, 3 taps from a book |
| My words row | list navigation | library → profile | yes |
| Profile actions | tertiary | profile → history/state | yes |
| Review card | session | front → answer → grade | yes |
| Native Back/X | escape | closes topmost sheet | yes |

Escape model: the profile is a single sheet over the page; the popup is closed before it opens. History is the only second modal, opened from the profile.

## 3. Grouping

| Group | Items | Logic | Result |
| --- | --- | --- | --- |
| Learning loop | Review, My words, This book's lookups | things the reader acts on | content first, counts visible |
| Word Wise | dictionary, visibility, position, threshold, marks, resume rule | everything that changes the reading page | dictionary is no longer buried in data settings |
| History and data | import, backfill | one-time/migration operations | destructive/one-shot actions separated |
| Profile | history, status, hide/show, close | actions on one word | state actions full width; close separated |

The old root mixed content and settings at one level, and put the dictionary among import operations. The new root keeps content first and makes “Set up” visible when no dictionary is selected.

## 4. Label audit (implemented labels)

| Old | New | Why |
| --- | --- | --- |
| Vocabulary library | **My words** | shorter, first-person, matches the object |
| Reading assistance | **Word Wise** | names the visible feature, not an abstraction |
| Show assistance in EPUBs | **Show Word Wise** | direct switch |
| Show Word Wise hints | **Show hints** | the section already says Word Wise |
| Word Wise position | **Hint position** | natural |
| Minimum lookups | **Minimum lookups** | retained; value shown on the row |
| Underline or highlight words | **Mark words I've looked up** | action, not implementation |
| Mark style | **Mark style** | retained |
| Resume assistance when looked up again | **Start helping again after a lookup** | says what happens |
| English–English dictionary | **Hint dictionary** | explains its job |
| Dictionaries and history | **History and data** | dictionary moved to Word Wise |
| Prepare hints and cards from saved lookups | **Build hints from earlier lookups** | plain verb |
| Status: Tracked | **Status: Learning** | no internal jargon |
| Ignored | **Hidden** | describes the result |
| Mark known | **Mark as known** | action consistency |
| Resume reading help | **Start helping again** | user language |
| Ignore word | **Hide this word** | result-oriented |
| Stop ignoring | **Show this word again** | reversible wording |
| Lookups: n · Details | **Word profile · n lookups** | navigation label, not a statistic |
| This book | **This book's lookups** | says what the report contains |
| No matching words | **No words match this view.** + **Clear search and filters** | cause + action |
| Vocabulary review | **Review** | same label as the menu |
| Reveal answer | **Show meaning** | what the reader gets |
| No cards are due for review. | **No cards yet / No cards are due / Review complete** | three different states |

## 5. Action placement

| Action | New location | Rationale |
| --- | --- | --- |
| Mark known | popup (direct) and profile | decision happens at the word; both lead to the same state |
| Hint dictionary | Word Wise first submenu | setup prerequisite is visible where hints are configured |
| Review | root, with due count | due work is visible without opening the screen |
| Clear search/filter | library empty state | recovery lives where the dead end occurs |
| Hide/show word | profile, confirmed | destructive state change is separated from Close |
| Import history | History and data, disabled after success | one-shot action cannot be retried blindly |
| Build hints | History and data, document-only | batch repair, not daily use |

## 6. Depth and breadth

- Deepest path: reading → menu → Tools → LexiRead → My words → word → history = 6 taps (was 7); the popup route is 3.
- Widest level: My words data page is capped at 10 rows with 5 chrome rows, matching one native Menu page.
- No orphan screens. Review, My words and This book's lookups are all reachable from the root; profile is reachable from the popup, library and stats.
- Two useful cross-links remain absent by design: Review does not link into My words, and This book does not link into Review. They are candidates for a later iteration, not prerequisites for the preview.
