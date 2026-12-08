# State model

## Word lifecycle

States: `untracked` (no row), `tracked` (Learning), `known`, `ignored` (Hidden), plus derived `eligible` (tracked ∧ count ≥ threshold).

| State | User-visible cue after redesign | Available actions | Transition feedback |
| --- | --- | --- | --- |
| untracked | no mark | deliberate lookup | count row appears |
| tracked below threshold | mark (if enabled) | look up | profile shows counts |
| eligible with hint | mark + hint | tap hint/word → popup; profile | popup count; hint source in profile |
| eligible without hint | mark only | popup/profile | profile says “No hint saved yet” |
| known | no mark | popup (if looked up), profile | timed “Help is off…” message; profile Start helping again |
| hidden | no mark | profile | confirmation on hide; Show this word again |
| dangling dictionary | mark may remain, no hint | profile | profile says “No hint dictionary selected”; root says Set up |

```mermaid
stateDiagram-v2
    [*] --> Untracked
    Untracked --> Tracked: reading lookup
    Tracked --> Eligible: lookup_count >= threshold
    Eligible --> Known: "I already know this word"
    Known --> Eligible: lookup with resume on
    Tracked --> Hidden: confirmed Hide
    Known --> Hidden: confirmed Hide
    Hidden --> Tracked: Show this word again
    Eligible --> Eligible: dictionary removed
```

## Card lifecycle

| State | Meaning | User-visible cue | Gap |
| --- | --- | --- | --- |
| absent | no definition/dictionary or below threshold | none | profile does not say “not in Review” |
| new | reviews=0, due at creation | appears in Review when due | no “new card” label |
| due | due_at ≤ now | Review count | count is only in root/Review |
| waiting | future due_at | no card in queue | no next-due date in empty state |
| learning | Again → +10 min | next Review session | no interval label outside the buttons |
| suppressed | word Known/Hidden | card disappears | not explained in profile |
| stale binding | card dictionary differs from current hint dictionary | Review answer says `From <old>` | old cards intentionally retain their definition source |

The preview keeps card state internal; the visible contract is the due count, the answer's `From` line, and interval previews on grades.

## Dictionary source

| State | Cue | Action |
| --- | --- | --- |
| unset | root `Word Wise Set up`; dictionary row `Choose` | choose a dictionary |
| selected + enabled | root `Word Wise On`; checked row | change/hide |
| selected but disabled/removed | root `Set up`; no checked dictionary; profile says no hint source | choose another; no silent stale source |
| none installed | dictionary submenu explains KOReader setup | enable a dictionary in KOReader |

## Review session

States: empty (no dictionary / no cards / nothing due), front, revealed, grading, complete.
The session shows progress in the title, a 350 ms reveal-to-grade guard, interval previews, distinct empty states, and a timed completion message.

## Lookup event

`reading` events carry book/path/chapter/excerpt/locator; `history` events carry imported provenance. Status changes are not events in this version. The timeline groups day/book/chapter and keeps the sentence.

## Coverage gaps still open

- Definition availability and card membership are not shown in the profile.
- Daily new-card limit is not surfaced.
- Overlay paint failure has no visible state.
- Status changes cannot be undone from the point of action beyond reopening the profile.
