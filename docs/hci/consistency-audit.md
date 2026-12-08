# Consistency audit

## Invariants

| Area | Expected invariant | Before | After | Remaining risk |
| --- | --- | --- | --- | --- |
| Screen title = menu label | same noun on entry and screen | Review → “Vocabulary review”; Details → “Lookup history” | Review → “Review”; My words → “My words”; Word profile → profile | history title is “Lookups for …” (acceptable specificity) |
| One action vocabulary | one verb per transition | I already know / Mark known / Resume / Ignore / Stop ignoring | I already know (popup), Mark as known, Start helping again, Hide/Show (profile) | popup direct phrase differs from profile by design |
| Status visible | status text wherever a word appears | only profile | library rows, profile, filters | popup does not show status; opening profile is one tap |
| Counts carry units | number + noun | `Lookups: 2`, bare `10` | `Word profile · 2 lookups`, `2 lookups · 1 book`, `10 · Known` | stats headings still generic |
| Empty states | message + next action | dim row / toast / zeros | library, Review, stats, dictionary | profile no-definition/card state missing |
| Destructive actions | confirm or undo | immediate | Hide confirmed; known has timed feedback | grade/import undo open |
| Close semantics | one dismissal per layer | popup + profile + timeline | one sheet profile; timeline second | timeline still stacks over profile |
| Report rows | not focusable/actionable | bold stats rows focused | select_enabled=false, shortcuts off | chapter rows still look like rows |
| Pagination | one pager | library manual page + native page | data page 10 + chrome 5 = native page 15 | large libraries still page manually |
| Dismissal labels | action names destination | three “Close” | profile “Close”, history “Close” | acceptable native convention |
| Marks | same meaning/contrast | gray/underline styles; dark bug | dark-aware ink; default underline | gray may resemble selection on device |
| Hint text | same truncation/ellipsis | `…` vs `...` | DB uses `…`; fitted paint uses `...` | normalize later if desired |

## Screen inventory

| Screen | Purpose | Main action | Empty/error state | Notes |
| --- | --- | --- | --- | --- |
| Dictionary popup | native entry + LexiRead actions | known / profile | no row if word not tracked | native dictionary order retained |
| Word profile | one word's state/history entry | history / status | missing hint source line | one sheet over page |
| Lookup history | grouped events | newer/earlier | “No lookups recorded” | chapter headings once per group |
| My words | all words | open profile | no words / no match + clear | status in row |
| This book | read-only report | word drill-down | no lookups + guidance | no keyboard focus on stats |
| Review | due-card session | show meaning / grade | 3 distinct empty states | progress + intervals + guard |
| Word Wise settings | hint/dictionary/display | toggle/choose | “Choose” + setup row | content-first root |
| History and data | import/backfill | import/build | imported row disabled | one-shot visible |

## Deliberate variation

- The popup's `I already know this word` is a first-person decision phrase; the profile uses the shorter `Mark as known`. This is deliberate: the popup is the decision point, the profile is a management sheet.
- Notes and stats use `TextViewer`/`Menu` differently because one is reading and the other is navigation; the same words and counts are used.
- The Q/W/E/R shortcuts are native `Menu` behavior on keyboard-capable devices, not plugin UI. They are absent on touch-only readers and disabled in This book.

## Top consistency breaks remaining

1. Profile does not show card/definition availability.
2. Review has no undo; grade conflicts still close the screen.
3. Timeline still stacks over the profile and cannot jump to the locator.
4. Backfill/import still lack progress/reset.
5. Reader-menu/gesture entry is still three taps away.
