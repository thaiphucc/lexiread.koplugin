# LexiRead product decisions

LexiRead helps readers who keep opening the dictionary for the same English words. It uses their own lookup history to offer help directly on the reading page. An optional review page uses the same vocabulary.

## Reading

- A lookup is an intentional request to see the full dictionary entry from the reading page. Holding a word and tapping a LexiRead hint count. An automatically shown hint, dictionary paging and flashcard review leave the count unchanged.
- The count is shared across books. The default threshold is three and users can change it. KOReader history contributes to the count. Historical records carry the source book title and time. New records can include the sentence, author, chapter and book location.
- Inline help uses a short default definition from the selected English–English dictionary. Above and below are selectable. Underlining has its own switch. When space is tight, the page layout takes priority over a hint.
- The dictionary popup has a direct **I already know this word** action. It hides both kinds of reading help globally. A later deliberate lookup can show them again. The user can turn that behavior off.

## Review and statistics

- Create a recognition card automatically when a word qualifies for reading assistance and has an English definition. Use a daily introduction limit. Review is a separate screen and FSRS owns due dates.
- The current book view shows all lookups, distinct words, repeated words, chapters with lookup activity and words looked up again after being marked known. Group historical title-only records with a known book when the match is unambiguous.
- Preserve one reading workflow in stock KOReader, ZenOS and SimpleUI. Home-screen integrations are a later milestone.

## Delivery and validation

The first implementation targets upstream KOReader 2026.07.1. Exercise the same synthetic EPUBs and local dictionary on Windows through a dedicated Ubuntu WSL2 instance. Test each interface in a separate KOReader profile. Use real e-readers afterwards to verify screen refresh, ergonomics and page-turn performance.

Track each reading event as a SQLite record. Store dictionary snippets with their source. Derive statistics from the records and make page paints consume cached vocabulary. Test the scheduling model against reference vectors. Package an installable plugin without network access or runtime dependency downloads.
