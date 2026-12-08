# Design critique: LexiRead before/after

## Overall impression

The reading page was already right: native text, a small gloss, a mark, no decoration. The surrounding product behaved like a settings utility. The redesign keeps the page quiet and moves status, hierarchy and recovery into the native sheets.

## Before → after

| Area | Before | After | Why |
| --- | --- | --- | --- |
| Root menu | three content views + two settings groups at one level | Review [due], My words [n], This book's lookups, Word Wise, History and data | content first; setup visible |
| Dictionary | buried under “Dictionaries and history” | first row of Word Wise, `Set up` when missing | prerequisite for hints/cards |
| Popup | `Lookups: 2 · Details` | `Word profile · 2 lookups` | destination, not a statistic |
| Known action | silent close | timed explanation and recovery path | global state must be legible |
| Profile | modal over a dead popup, metadata-heavy, 3-cell action row | one sheet, status/hint source, full-width actions, Hide confirmed | no inert controls, fewer mis-taps |
| Library | controls + bare count + generic empty row | My words, status/count rows, cause-specific empty state + Clear | state at a glance, recovery |
| History | wall of repeated date/book/chapter | grouped day/book/chapter | scanning memory |
| This book | focusable inert stat rows | read-only report; word rows actionable; empty state | no false affordance |
| Review | bare word, no progress, ambiguous empty/completion | progress title, gloss-first answer, interval previews, distinct empty states, completion message | session shape |
| Hints | tiny, black-only, could vanish on dark pages | 16/14/12 px, light ink on dark, word-boundary fit | legibility and contrast |
| Gray mark | darken always | darken/lighten by page | dark-mode visibility |

## Visual hierarchy

- **Reading page:** word/mark first, gloss second, page content still dominates. The hint remains caption-sized, not body text.
- **Popup:** native dictionary entry first; LexiRead actions at the bottom are separate, full-width rows.
- **Profile:** word/status/hint source before dates; history and status actions are full-width; Close is separated.
- **My words:** title, three controls, then state-bearing rows; status is text, not color.
- **Review:** title carries progress; answer starts with the gloss; grades carry interval labels.
- **This book:** bold section headings, right-aligned counts, no focus squares on non-actions.

## Native/E Ink fit

- Only native widgets outside the page overlay.
- No color semantics; status is text.
- Minimal refresh churn: timed messages for state feedback; no animations.
- Hint faces remain small but are now derived from the line box (up to 75%) and use dark-aware ink.
- Space-first hint policy retained: drop or truncate before covering text.

## What still needs a designer/device

- Hint touch target and first-hint affordance (no coach mark yet).
- Gray-mark legibility and ghosting on 16-gray hardware.
- Page-turn behavior when a tap lands near a marked word.
- Hardware-key operation of Review/History `TextViewer` buttons.
- Long translated labels in German/Vietnamese on 600 px.
