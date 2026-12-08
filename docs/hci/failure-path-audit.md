# Failure-path audit

| Category | Case | Before | After | Remaining |
| --- | --- | --- | --- | --- |
| Setup | No hint dictionary | marks but no hints/cards; Review “No cards due” | root `Word Wise Set up`; dictionary row `Choose`; Review says choose a dictionary; profile says no hint source | no first-run coach mark |
| Setup | No dictionaries installed | only `None` | `None (turn off hints)` + row explaining KOReader dictionary setup | no direct jump to KOReader settings |
| Setup | Selected dictionary removed | hints vanish silently | root `Set up`, no checked row, profile no hint source | no one-time “dictionary removed” message |
| Empty library | No words | dim “No matching words” | **No words yet** + “Look up a word while reading…” | — |
| Empty library | No search/filter match | same dead row | **No words match this view** + **Clear search and filters** | — |
| Empty stats | No lookups in book | two zero rows | **No lookups in this book yet** + “Hold a word…” | — |
| Empty review | No dictionary | “No cards are due” | “Choose an English–English dictionary under Word Wise…” | — |
| Empty review | No cards yet | same | “Words enter Review after you look them up several times…” | — |
| Empty review | Nothing due | same | “No cards are due. Come back when the next card is scheduled.” | next due date not shown |
| Loading | Import history | synchronous parse, no progress | row disabled after success; import copy clearer | still synchronous; preview/progress open |
| Loading | Backfill definitions | silent batches | unchanged | progress/completion open |
| Error | Overlay paint failure | log only, session-wide latch | unchanged | one-time message + page recovery open |
| Error | Corrupt DB / read-only dir | generic toast | unchanged | reset/backup recovery open |
| Error | Grade conflict | viewer closes + toast | unchanged; copy says “Reopen Review” | keep viewer + Reload action open |
| Error | Double tap after reveal | immediate Good grade | 350 ms guard | undo still open |
| Destructive | Hide word | immediate | confirmation explains effect | undo still open |
| Destructive | Import history | one-shot, no confirm | disabled after success | re-import/reset open |
| Unsupported | Scroll/two-page/non-EPUB | no hint, no message | unchanged | menu annotation open |
| Accessibility | Dark page | hints/marks could vanish | light ink + lightenRect | device contrast check |
| Accessibility | Tiny hint target | 10–14 px | 16/14/12 px, word-boundary truncation | 44 px-class target / device check |
| Accessibility | Static stats focusable | Q/W/E/R focus on dead rows | `select_enabled=false`, shortcuts off | — |

## Current empty-state contract

Every empty screen answers: **what is empty**, **why**, and **what to do next** with one action where recovery is possible. Library, Review, This book and the dictionary menu are covered. The word profile still lacks “no definition/card” diagnostics; that is the next failure-state addition.
