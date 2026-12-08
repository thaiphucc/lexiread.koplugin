# Cognitive walkthrough

Personas: first-time reader (FT), returning reader (RT), frequent reviewer (FR). Evidence: native probe screenshots, source, and the four independent audits.

## Task 1 — Discover and enable Word Wise

| Step | Goal | Cue | Action | FT | RT | Recommendation / status |
| ---: | --- | --- | --- | --- | --- | --- |
| 1 | Get help for repeated words | Reading page, no mark before threshold | Keep reading | goal unclear | knows the feature | first-hint coach mark still open |
| 2 | Find LexiRead | Tools → More tools → LexiRead | open menu | 3 taps | 3 taps | root counts help decide whether to enter; shortcut still open |
| 3 | Understand effective state | `Word Wise [On/Off/Set up]` | inspect | clear enough | clear | implemented |
| 4 | Choose dictionary | `Hint dictionary [en-en/Choose]` | choose | visible | visible | implemented; no-dictionary row explains KOReader setup |
| 5 | Tune display | Word Wise submenu | change | labels now direct | direct | implemented; dependent-disabling still open |
| 6 | Verify effect | hint appears after threshold | look up | no “2 of 3” yet | can infer | profile shows counts; popup still does not show threshold progress |

## Task 2 — Look up and mark known

| Step | Goal | Cue | Action | Breakdown before | After |
| ---: | --- | --- | --- | --- | --- |
| 1 | See definition | native long-press | hold | works | works |
| 2 | Mark known | direct popup row | tap | silent global change | timed explanation + recovery |
| 3 | Resume help | profile | open profile | buried; popup stacked | `Start helping again`, one sheet |
| 4 | Resume by lookup | setting on | look up again | silent resume | product rule remains; no toast yet |

## Task 3 — Word profile and history

| Step | Goal | After redesign |
| ---: | --- | --- |
| 1 | Open profile | `Word profile · n lookups` — navigation label, not “Details” |
| 2 | Understand state | word, `n lookups · m books`, Learning/Known/Hidden, hint source, last/first |
| 3 | See history | grouped day/book/chapter; “Newer/Earlier lookups” |
| 4 | Change status | full-width action; Hide asks confirmation; Close separated |
| 5 | Return | Close returns to the page; popup is not left visible but inert |

Remaining: history entries do not jump to the stored locator; status changes are not timeline events.

## Task 4 — Review

| Step | Goal | After redesign |
| ---: | --- | --- |
| 1 | Decide whether to review | root `Review [n due]` |
| 2 | Start | `Review · 1 of n` |
| 3 | Recall | word front, `Show meaning` |
| 4 | Check | definition first, source, one context sentence |
| 5 | Grade | interval previews; 350 ms guard against the reveal-position double tap |
| 6 | Finish | `Review complete — n cards.`; empty reasons are separated |

Remaining: undo last grade; daily new-card limit message; keyboard mappings.

## Task 5 — This book

| Step | Goal | After redesign |
| ---: | --- | --- |
| 1 | Open | root label says “This book's lookups”; disabled row says “Open a book” |
| 2 | Read totals | rows are non-selectable; no false keyboard focus |
| 3 | Drill into a word | repeated-word rows still open the profile; status change refreshes the report |
| 4 | Understand scope | empty state points to holding a word; “all time” label still open |

## Task 6 — My words

| Step | Goal | After redesign |
| ---: | --- | --- |
| 1 | Scan | status + count per row |
| 2 | Filter | Search / Show / Sort; Learning/Known/Hidden |
| 3 | Recover from empty | cause-specific message + Clear action |
| 4 | Open a word | profile one sheet; returns with filter state |

## Most likely remaining failures

1. First-time reader does not see any LexiRead cue before the threshold; no coach mark.
2. No dictionary → root says “Set up”, but the reader must find Tools → More tools first.
3. Review grade undo is absent; a wrong grade is still final.
4. History cannot jump to the passage.
5. Hint touch target is larger but not verified on a real 6-inch panel.
