# LexiRead for KOReader

LexiRead turns the words you look up while reading into short English definitions on the page, a cross-book vocabulary library, and offline review cards. It runs inside KOReader and keeps vocabulary data on the device. Network access is used only when you check or download an update; no account is required.

Release **v0.5.0** is a preview for KOReader 2026.07.1.

<p align="center">
  <img src="docs/showcase/word-wise.png" alt="LexiRead Word Wise hint above a word in Alice's Adventures in Wonderland" width="420">
</p>

## What it does

- **Word Wise on the reading page.** After a word reaches your lookup threshold, LexiRead shows a short gloss above or below it. The built-in offline glossary works out of the box; you can switch to an installed StarDict dictionary, change position, underline style, or turn hints off.
- **A word profile with context.** The dictionary popup opens a one-sheet profile with a saved definition, recent reading context, status, counts, and grouped history. Jump Back returns to the book and locator for a selected lookup.
- **Known and hidden states.** Mark a word as known or hide it from reading help and Review. A later deliberate lookup can resume help, depending on your setting.
- **My words.** Search, filter and sort the vocabulary library by status, recency, count or alphabet.
- **Review.** Eligible words become recognition cards when a local definition exists. Reveal shows the full saved entry from the selected dictionary or KOReader’s first enabled dictionary when available. FSRS-6 schedules due dates, and each grade button previews the next interval. The default introduction limit is 20 new cards per day.
- **This book.** A read-only report shows lookup totals, distinct words, repeated words, chapter activity and lookups after a word was marked known.
- **Updates without a cable.** About and updates checks the official GitHub release, shows the release notes, downloads and verifies the ZIP, and asks before restarting KOReader.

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
  <img src="docs/showcase/about-updates.png" alt="LexiRead About and updates" width="320">
</p>

The Word Wise image uses Alice's Adventures in Wonderland. The other captures use the deterministic test book. All screenshots come from a 600 x 800 KOReader session. The full 39-page dossier with every captured screen, state and blocker is in [LexiRead product and screen dossier](docs/LexiRead-Showcase-v0.4.0.pdf).

## Install the preview

1. Download [lexiread.koplugin.zip](https://github.com/thaiphucc/lexiread.koplugin/releases/latest) from the latest release.
2. Unzip it and copy the `lexiread.koplugin` folder into KOReader's `plugins` directory. The folder must contain `main.lua` and `_meta.lua`.
3. Restart KOReader and open a paginated EPUB.
4. Open **Tools > More tools > LexiRead** for Review, My words, This book, Word Wise, History and data, and About and updates. The built-in glossary is selected by default.

Look up a word three times, then return to a page that contains it. The default threshold is three. Open the dictionary popup to reach **Word profile** or **I already know this word**. Use **Lookup history** in a word profile to jump back to a saved reading position.

The reader menu opens a single LexiRead home with Review, My words, This book, Word Wise, History and data, and About and updates. Settings stay open while you adjust them; feature screens use **Back to LexiRead** or **Close**. In Review, Back preserves the session and Close ends it. Native Review close controls match the explicit Close action.

## Updates

LexiRead checks the official [GitHub Releases](https://github.com/thaiphucc/lexiread.koplugin/releases) feed, not App Store or another marketplace. Automatic checks are optional and off by default.

1. Open **Tools > More tools > LexiRead > About and updates > Check for updates**.
2. Review the available version, release date, download size and release notes.
3. Choose **Download and install** only when you want to update.
4. Choose **Restart now** or **Restart later**. The new version becomes active only after KOReader restarts.

The ZIP and its SHA-256 checksum are downloaded, checked, and inspected before installation. The updater verifies the plugin root, required files, version, paths, and file types. It stages the update beside the installed plugin, backs up the current plugin and vocabulary database, and restores the plugin if replacement fails.

LexiRead keeps vocabulary, definitions, lookup history, FSRS state, review history, and settings outside the plugin directory. An update does not overwrite that data. A restart is required because KOReader has already loaded the current Lua modules.

The updater is a separate module set under `lexiread.koplugin/lexiread/update/`. It does not depend on App Store at runtime.

## Requirements and scope

- KOReader 2026.07.1 is the tested version. The plugin uses public KOReader APIs, but older releases are not tested.
- A compact offline English glossary is bundled for Word Wise. You can instead choose an installed StarDict dictionary with English definitions. Native dictionary lookup still uses your installed dictionaries.
- Inline Word Wise rendering is limited to EPUBs in paginated, single-page view. Lookups, profiles, My words and Review also work for other document formats that KOReader can open.
- The bundled glossary contains 29,595 short entries. It is not a full dictionary and may omit a word or a sense. A missing or too-wide gloss produces no hint; LexiRead never paints a truncated or headword-only hint. When you select a StarDict source, the hint uses its first usable complete gloss and the native popup retains all senses and navigation.
- LexiRead stores its database at `settings/lexiread.sqlite3` in the KOReader data directory. Close KOReader before copying it as a backup.
- There is no vocabulary upload, telemetry, AI service, or account. Network access happens only when you check or download an update. The plugin package itself has no runtime download step.
- Update checks use the official GitHub release API and release assets. See [update behavior, verification and recovery](docs/updater.md). Jump Back is documented in [jump back to reading context](docs/jump-back.md).

## Validation

The final source checks were run on KOReader 2026.07.1 through Linux x86-64 in WSLg:

- 19 of 19 unit and UI-model suites passed.
- The native probe passed on stock KOReader, ZenOS 4.4.0, ZenOS 4.4.1 and SimpleUI 3.1.1.
- The bundled-glossary native probe passed, including first-open persistence and review.
- Showcase empty/populated states and the final packaged ZIP were checked.
- 15 of 15 dictionary checks passed across plain, HTML, GCIDE, WordNet and the full `en-en` source.
- 69 real-book checks passed against Alice's Adventures in Wonderland and The Adventures of Sherlock Holmes.
- The koplugin validator reported 0 errors and 0 warnings, with two notes because `luajit` and `luacheck` were not on the Windows host. KOReader's LuaJIT ran the full unit suite in WSL.

One earlier ZenOS run hit a transient error in ZenOS's own `dict_quick_lookup` module while a popup closed. Four later runs, including the final matrix, passed. The dossier records the event.

Physical E Ink hardware has not been used for this build. Contrast, ghosting, touch target accuracy, page-turn interaction near a marked word, hardware keys and battery use still need a Kobo or Kindle check.

## Development

Build the installable archive with Python 3:

```sh
python tools/package.py --tag v0.5.0
```

The archive contains one top-level `lexiread.koplugin` directory, Lua sources, the bundled hint glossary, its license notices, and the plugin license. The test StarDict sources and test books live in the git-ignored `.lexiread-local` directory and are never packaged.

The test runner uses KOReader's LuaJIT and SQLite build in WSL. See [Windows verification](docs/windows-testing.md), [dictionary evidence](docs/dictionaries.md), [real-book checks](docs/real-books.md), [product decisions](docs/product.md), [the redesign](docs/redesign.md), [Jump Back](docs/jump-back.md) and [in-app updates](docs/updater.md).

The GitHub workflow runs the unit suite, verifies the ZIP on every push, and prepares a draft release when a `v*` tag is pushed.

## License and data

The plugin is licensed under [AGPL-3.0-or-later](LICENSE). The bundled hint glossary and its provenance are documented in [HINTS-LICENSE.md](lexiread.koplugin/HINTS-LICENSE.md). The separate `en-en` test source is distributed under CC-BY-SA-4.0 by the `koreader-dicts` project; attribution and checksums are in [dictionary evidence](docs/dictionaries.md).
