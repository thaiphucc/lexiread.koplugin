# Review settings

Review settings live under **Tools → LexiRead → Review settings** in the native
KOReader menu. Every setting has a default that preserves the original review
behavior. Settings are stored in LexiRead's settings table, not in the plugin
directory, so updates keep them.

## Daily plan

| Key | Default | Meaning |
| --- | --- | --- |
| `review_new_per_day` | 20 | Maximum new words introduced per day. `Off` stops new words; `No limit` removes the daily cap. |
| `review_day_start` | Midnight | Hour that starts a new review day: midnight, 3 AM, 4 AM, or 5 AM. |
| `review_order` | Due first | Due words first, new words first, or all due cards ordered by due date. |
| `review_session_size` | All due | Optional cap of 10, 20, or 50 words per session. |

The menu row summarizes the current new-word limit. The Review list also shows
the daily limit or an empty queue separately.

## Answer

| Key | Default | Meaning |
| --- | --- | --- |
| `review_dictionary` | Follow Word Wise | Dictionary for full answers. `Follow Word Wise` keeps the previous behavior; any enabled native dictionary can be selected. |
| `review_show_context` | on | Show the saved reading sentence. |
| `review_show_dictionary` | on | Show which dictionary supplied the answer. |
| `review_show_hint` | off | Show the short hint above the full answer when it is non-empty and different from the definition. |
| `review_card_mode` | Show answer | `Recall first` hides the entry until **Show answer** is tapped, then shows the grade buttons. |

Selecting a dictionary prepares its full entries for earlier lookups. If it
lacks an entry, Review uses an available saved definition. The dictionary
selected in Word Wise still supplies the short definitions on the page.

## Intervals

| Key | Default | Meaning |
| --- | --- | --- |
| `review_target_retention` | 90% | Desired recall probability. Lower values lengthen intervals; 80%, 85%, 90%, and 95% are available. |
| `review_max_interval` | 100 years | Maximum due-date interval: 30 days, 90 days, 1 year, 10 years, or 100 years. Stored FSRS stability is not changed. |
| `review_again_minutes` | 10 | Delay for the Again button: 5, 10, 15, or 30 minutes. |

Target retention changes only the scheduled interval, not the FSRS memory
state. The default 90% produces the same intervals as the published FSRS-6
vectors. Interval previews and the actual grade use the same settings snapshot.

## Session

| Key | Default | Meaning |
| --- | --- | --- |
| `review_undo_depth` | 1 | Number of grades that can be undone in the current session: off, 1, 3, or 5. Undo history is intentionally in-memory and ends with the session. |
| `review_show_intervals` | on | Show the next interval on Again/Hard/Good/Easy buttons. |

## Long-press help

LexiRead rows support long-press help in both native menu styles:

- In KOReader's **TouchMenu**, help uses the native `help_text` mechanism. A
  long press on a row, including a disabled row, shows its purpose and usage.
- In LexiRead's classic **Menu** screens (My words, This book, Review), a long
  press shows an `InfoMessage`. If the row already has a hold action, such as
  opening a word's lookup history, the help dialog keeps that action as an
  explicit button instead of replacing it.

The `lexiread/help.lua` helper supplies both paths. It does not use a generic
`showHelp` API because KOReader does not provide one.

## Verification

- `tests/review.lua` covers answer toggles, recall mode, session caps, interval
  visibility, new-word limits, review order, and undo depth.
- `tests/store.lua` covers `max_new = 0`, `max_new = -1`, all three orderings,
  invalid-order fallback, and the saved short hint.
- `tests/fsrs.lua` keeps the published default vectors and adds retention,
  interval-cap, and Again-delay checks.
- `tests/schedule.lua` covers custom day-start hours.
- `tests/help.lua` covers native help text and the classic-menu help dialog,
  including preservation of an existing hold action.
