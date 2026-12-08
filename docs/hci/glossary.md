# Canonical glossary

## Terms

| Term | Type | Exact meaning | Where used |
| --- | --- | --- | --- |
| **Word Wise** | feature | Reading help that marks and glosses words on the page | root menu, settings, docs |
| **Hint** | noun | The short English gloss painted above/below an eligible word | Word Wise settings, overlay, docs |
| **Mark** | noun | The underline/dotted underline/gray treatment on a looked-up word | Word Wise settings, overlay |
| **Lookup** | noun | One deliberate request for a full dictionary entry from the reading page | counts, library, stats |
| **Word profile** | screen | The one-sheet view of a word's status, counts, hint source and history entry point | popup row, docs |
| **Lookup history** | screen | The dated, grouped list of a word's lookups | profile action, screen title |
| **Learning** | status | Tracked word that is receiving help; may enter Review at the threshold | filters, profile, library |
| **Known** | status | The reader says they know it; reading help is hidden | status, actions |
| **Hidden** | status | Reader hid the word; no hints or cards until shown again | filters, profile |
| **Eligible** | internal | Learning ∧ count ≥ threshold; never shown as a label | code only |
| **Card** | noun | A recognition review item | Review, docs |
| **Review** | screen/action | The due-card session | root, screen title |
| **My words** | screen | The vocabulary library | root, title |
| **This book's lookups** | screen | Per-book lookup report | root, title |
| **Imported history** | provenance | Lookups loaded from KOReader's `lookup_history.lua` | history/stats copy |

## Avoid / use instead

| Avoid | Use | Reason |
| --- | --- | --- |
| Tracked | Learning | internal jargon |
| Ignored | Hidden | describes the result |
| Details | Word profile | vague destination |
| Reading assistance | Word Wise | names the visible feature |
| Vocabulary library | My words | shorter, first-person |
| Resume reading help | Start helping again | user language |
| Prepare hints and cards from saved lookups | Build hints from earlier lookups | plain verb |
| No matching words | No words match this view. / No words yet. | cause-specific |
| Unassigned imported lookups sharing this title | Imported lookups with an unclear book | plain language |
| No cards are due for review. | No cards yet. / No cards are due. / Review complete. | four different states |

## Status model

| Status | Label | Meaning | Enters when | Leaves when |
| --- | --- | --- | --- | --- |
| `tracked` | Learning | help is on; counts toward eligibility | first reading lookup/import | set Known or Hidden |
| `known` | Known | help hidden; may resume on a later lookup if the setting is on | popup “I already know this word” or profile “Mark as known” | lookup with resume on, or profile “Start helping again” |
| `ignored` | Hidden | help and cards off until explicitly shown again | profile “Hide this word” (confirmed) | profile “Show this word again” |

## Action vocabulary

| Action | Effect | Surface |
| --- | --- | --- |
| I already know this word | set Known; hide help globally | popup |
| Mark as known | set Known | profile |
| Start helping again | set Learning | profile |
| Hide this word | set Hidden, with confirmation | profile |
| Show this word again | set Learning | profile |
| Word profile · n lookups | open profile | popup |
| Show meaning | reveal review answer | Review |
