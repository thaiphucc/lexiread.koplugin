# LexiRead for KOReader

LexiRead turns the words you look up while reading into short English definitions on the page, a cross-book vocabulary library, and offline review cards. It runs inside KOReader, keeps its data on the device, and never needs an account or a network connection.

Release **v0.4.0** is a preview for KOReader 2026.07.1.

<p align="center">
  <img src="docs/showcase/word-wise.png" alt="LexiRead Word Wise hint above a word in Alice's Adventures in Wonderland" width="420">
</p>

## What it does

- **Word Wise on the reading page.** After a word reaches your lookup threshold, LexiRead shows a short gloss above or below it. You can switch the position, underline style or hint display independently.
- **A word profile with context.** The dictionary popup opens a one-sheet profile with the lookup count, books, last lookup, status, captured sentences and a grouped history by day, book and chapter.
- **Known and hidden states.** Mark a word as known or hide it from reading help and Review. A later deliberate lookup can resume help, depending on your setting.
- **My words.** Search, filter and sort the vocabulary library by status, recency, count or alphabet.
- **Review.** Eligible words become recognition cards when a local definition exists. FSRS-6 schedules due dates, and each grade button previews the next interval. The default introduction limit is 20 new cards per day.
- **This book.** A read-only report shows lookup totals, distinct words, repeated words, chapter activity and lookups after a word was marked known.

<p align="center">
  <img src="docs/showcase/popup.png" alt="LexiRead actions in the native KOReader dictionary popup" width="300">
  <img src="docs/showcase/profile.png" alt="LexiRead word profile with status, history and actions" width="300">
</p>

<p align="center">
  <img src="docs/showcase/review.png" alt="LexiRead Review answer with interval previews" width="300">
  <img src="docs/showcase/library.png" alt="LexiRead My words library with status in each row" width="300">
</p>

<p align="center">
  <img src="docs/showcase/settings.png" alt="LexiRead Word Wise settings" width="320">
</p>

The Word Wise image uses Alice's Adventures in Wonderland. The other captures use the deterministic test book. All screenshots come from a 600 x 800 KOReader session. The full 39-page dossier with every captured screen, state and blocker is in [LexiRead product and screen dossier](docs/LexiRead-Showcase-v0.4.0.pdf).

## Install the preview

1. Download [lexiread.koplugin.zip](https://github.com/thaiphucc/lexiread.koplugin/releases/latest) from the latest release.
2. Unzip it and copy the `lexiread.koplugin` folder into KOReader's `plugins` directory. The folder must contain `main.lua` and `_meta.lua`.
3. Restart KOReader and open a paginated EPUB.
4. Open **Tools > More tools > LexiRead > Word Wise > Hint dictionary** and choose an installed English to English dictionary.

Look up a word three times, then return to a page that contains it. The default threshold is three. Open the dictionary popup to reach **Word profile** or **I already know this word**. Open **Tools > More tools > LexiRead** for Review, My words, This book, Word Wise and History and data.

## Requirements and scope

- KOReader 2026.07.1 is the tested version. The plugin uses public KOReader APIs, but older releases are not tested.
- You need an installed StarDict dictionary with English definitions. LexiRead does not bundle dictionary data.
- Inline Word Wise rendering is limited to EPUBs in paginated, single-page view. Lookups, profiles, My words and Review also work for other document formats that KOReader can open.
- The hint uses the first usable gloss from the selected dictionary. The native dictionary popup retains all senses and navigation.
- LexiRead stores its database at `settings/lexiread.sqlite3` in the KOReader data directory. Close KOReader before copying it as a backup.
- There is no server, API, AI service, telemetry or account. The plugin package has no runtime download step.

## Validation

The final source checks were run on KOReader 2026.07.1 through Linux x86-64 in WSLg:

- 10 of 10 unit and UI-model suites passed.
- The native probe passed on stock KOReader, ZenOS 4.4.1 and SimpleUI 3.1.1.
- The final ZIP passed the same probe on all three profiles after extraction.
- 15 of 15 dictionary checks passed across plain, HTML, GCIDE, WordNet and the full `en-en` source.
- 69 real-book checks passed against Alice's Adventures in Wonderland and The Adventures of Sherlock Holmes.
- The koplugin validator reported 0 errors and 0 warnings, with two notes because `luajit` and `luacheck` were not on the Windows host. KOReader's LuaJIT ran the full unit suite in WSL.

One earlier ZenOS run hit a transient error in ZenOS's own `dict_quick_lookup` module while a popup closed. Four later runs, including the final matrix, passed. The dossier records the event.

Physical E Ink hardware has not been used for this build. Contrast, ghosting, touch target accuracy, page-turn interaction near a marked word, hardware keys and battery use still need a Kobo or Kindle check.

## Development

Build the installable archive with Python 3:

```sh
python tools/package.py --tag v0.4.0
```

The archive contains one top-level `lexiread.koplugin` directory and the plugin license. The dictionary and test books live in the git-ignored `.lexiread-local` directory and are never packaged.

The test runner uses KOReader's LuaJIT and SQLite build in WSL. See [Windows verification](docs/windows-testing.md), [dictionary evidence](docs/dictionaries.md), [real-book checks](docs/real-books.md), [product decisions](docs/product.md) and [the redesign](docs/redesign.md).

The GitHub workflow runs the unit suite, verifies the ZIP on every push, and prepares a draft release when a `v*` tag is pushed.

## License and data

The plugin is licensed under [AGPL-3.0-or-later](LICENSE). Dictionary data is not part of the plugin. The `en-en` test source is distributed separately under CC-BY-SA-4.0 by the `koreader-dicts` project; attribution and checksums are in [dictionary evidence](docs/dictionaries.md).
