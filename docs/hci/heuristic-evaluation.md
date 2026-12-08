# Heuristic evaluation

Method: Nielsen's 10 heuristics, severity 0–4, anchored to the current LexiRead source and native 600×800 probe screenshots. Status is what this redesign changed, not a claim that the rest is solved.

| ID | Heuristic | Screen/flow | Evidence | Severity | Status after redesign |
| --- | --- | --- | --- | ---: | --- |
| H01 | Visibility of system status | First hint / menu | Hints appeared with no attribution; no menu status | 3 | Root shows `Word Wise On/Off/Set up`, dictionary and counts; first-hint coach mark still open |
| H02 | Visibility of system status | Popup → known | Global state changed and popup closed silently | 3 | Timed message explains help is off and how to resume; profile is reversible |
| H03 | Visibility of system status | Review | No progress or due count | 3 | `Review · n of m` title + due count in root |
| H04 | Visibility of system status | Import/backfill | No progress or completion | 2 | Import row disables after success; backfill still has no progress |
| H05 | Visibility of system status | My words | No status; bare count | 2 | `N · Learning/Known/Hidden` per row |
| H06 | Visibility of system status | Hint vs popup | Hint source not shown | 2 | Profile shows `Hint from <dictionary>` or missing-source copy; popup source order still native |
| H07 | Match system/real world | Menus/profile/stats | “Tracked”, “Details”, “Minimum lookups”, reconciliation jargon | 2 | Learning/Hidden, Word profile, hint dictionary; reconciliation copy simplified |
| H08 | Match system/real world | Review grades | Four labels, no consequence | 3 | Interval previews (`Good · 6d`) |
| H09 | User control and freedom | Profile over popup | Dead native controls behind modal | 3 | Popup closes before profile; one sheet over page |
| H10 | User control and freedom | Profile actions | Mark known / Ignore / Close in one row | 3 | Full-width status actions; Hide confirmed; Close separated |
| H11 | User control and freedom | Review grading | Immediate advance, no undo | 2 | 350 ms reveal guard; undo still open |
| H12 | User control and freedom | Import history | One-shot with no preview/reset | 2 | Disabled after success; preview/reset still open |
| H13 | Consistency/standards | Native vocab builder vs LexiRead | Two vocabulary systems | 2 | Documented; no core patching |
| H14 | Consistency/standards | Same action, different labels | Mark known vs I already know | 2 | “Mark as known”, “Start helping again”, “I already know this word” intentionally direct in popup |
| H15 | Consistency/standards | Dependent settings | Toggles active with no dictionary | 2 | Root “Set up” and dictionary row; dependent disabling still open |
| H16 | Consistency/standards | This book | Count rows/headings focused but inert | 3 | `select_enabled=false`, shortcut icons off, empty state |
| H17 | Consistency/standards | Gray mark | Resembles selection | 2 | Dark-mode aware; default remains underline; device check needed |
| H18 | Error prevention | No dictionary | Marks but no hints/cards; Review said nothing due | 4 | Root `Set up`, dictionary copy, Review empty state; still no first-run modal |
| H19 | Error prevention | Hide word | Immediate global hide | 2 | Confirmation explains effect |
| H20 | Error prevention | Review empty | “No cards due” for four causes | 3 | No dictionary / no cards / nothing due / complete are distinct |
| H21 | Recognition/recall | Review entry | No due count | 2 | Root `Review [n due]` |
| H22 | Recognition/recall | History | Repeated date/book/chapter | 2 | Grouped by day/book/chapter; times still repeated |
| H23 | Recognition/recall | Library empty | Dead “No matching words” | 2 | Cause + Clear action |
| H24 | Recognition/recall | This book scope | No scope label / jargon | 2 | Empty state, plain rows; “all time” label still open |
| H25 | Flexibility/efficiency | All screens | Three taps to menu | 3 | Counts reduce wasted trips; reader-menu shortcut still open |
| H26 | Flexibility/efficiency | Review hardware keys | No key mapping | 2 | Native TextViewer buttons; explicit keys still open |
| H27 | Flexibility/efficiency | History paging | Newer/Older only | 2 | Renamed; filters/jumps still open |
| H28 | Aesthetic/minimalist | Popup/profile | Many competing actions | 2 | Profile one-sheet; popup still carries native + LexiRead rows |
| H29 | Aesthetic/minimalist | Hint | Tiny, anonymous | 3 | 16/14/12 px and dark ink; border/coach mark still open |
| H30 | Error recovery | Any failure | Generic “see the log” | 2 | Some copy improved; cause-specific recovery still open |
| H31 | Help/documentation | All | No on-device help | 3 | Design docs only; About/Help screen open |

## Top five after this pass

1. **Dictionary setup must remain visible** — the root `Set up` state and Review empty state reduce the severity-4 silent half-configuration, but a first-run prompt is still a candidate.
2. **Review is now a session** — progress, interval previews, distinct empty states and completion feedback are implemented; undo last grade and daily-limit copy remain.
3. **One-sheet word profile** — dead controls behind the modal are gone; history is still a second sheet.
4. **Reports vs false affordances** — This book is read-only/focus-safe; My words rows expose status.
5. **Hint legibility** — size and dark-mode ink improved; touch-target and first-hint affordance need device testing.

## Structural work still open

- First-run setup/coach mark.
- Review undo and daily-new-limit state.
- Reader-menu/gesture shortcut.
- Import preview/reset and definition-job progress.
- Hardware-key review controls.
- E Ink verification of 1 px marks and gray style.
