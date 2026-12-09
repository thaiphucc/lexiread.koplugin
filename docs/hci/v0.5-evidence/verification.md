# v0.5.0 final verification

Date: 2026-12-09
Branch: `ux/reading-first-v0.5`

## Automated checks

- 19/19 unit and UI-model suites passed on KOReader 2026.07.1 LuaJIT/SQLite in WSL.
- Native probes passed on stock KOReader, ZenOS 4.4.0, ZenOS 4.4.1 and SimpleUI 3.1.1.
- The stock bundled-glossary probe passed, including first-open hint persistence and Review.
- Empty and populated showcase probes passed.
- The packaged ZIP passed the native stock probe after extraction.

## Package

- `lexiread.koplugin.zip`: 30 entries.
- SHA-256 after the WSLg follow-up fixes: `53f0a989080cf5683bbcb56ed43d06bd5523cf573f2f65087421895f0d8a13b0`.
- Bundled glossary: 29,595 entries, SHA-256 `63a2e02cf063414b05383464f0f28dc399239d90d33ef796f04643963e56b0bb`.
- SQLite `integrity_check`: `ok`.
- The glossary includes concise entries for `argument`, `bank`, `review`, `light`, `set`, `word`, `abandon`, and `profiteer`.

## Independent review

The requested `openai-codex/gpt-6.2-sol-high` model was unavailable. The user-approved `openai-codex/gpt-6.1-sol` fallback was used once. It found no release blocker; its high/medium findings were fixed and covered before the final matrix:

- complete hints only; no on-page truncation;
- Review queue revalidation and native close semantics;
- canonical hub entry, persistent settings, and accurate nested Back labels;
- one-page My words batches;
- ZenOS partial-action fallback;
- wrapped dictionary continuation lines;
- async updater network transfers;
- cached invalid-hint rejection and real Jump Back probe selection.

## WSLg follow-up

- Re-downloaded the pinned edition of *Alice’s Adventures in Wonderland* from Project Gutenberg and verified its SHA-256. Native reading probes opened the book and exercised lookup, word marks and tap targets on separate words.
- The Alice and Sherlock Holmes dictionary matrix passed 69 checks across en-en, GNU GCIDE and Princeton WordNet, including inflected forms.
- The native stock, ZenOS 4.4.0, ZenOS 4.4.1 and SimpleUI probes covered the full dictionary entry in Review and Undo after returning from the daily new-card limit. SQLite tests preserved an existing review schedule across database migration.

## Limits

No physical E Ink hardware was available. Contrast, ghosting, touch target accuracy, page turns near a marked word, hardware keys, and battery use remain unverified. The ZenOS lower-half sheet is the user's `Dock to bottom` setting and is not overridden.
