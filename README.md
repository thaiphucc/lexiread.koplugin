# LexiRead for KOReader

Build an English vocabulary from the books you read.

LexiRead puts short Word Wise hints inside KOReader, remembers where you met
each word, and schedules offline reviews. Your reading context connects the
page, the word and the next review, without moving your vocabulary to a cloud
service.

**v0.7.2 Beta for KOReader 2026.07.1.**
[Download the beta](https://github.com/thaiphucc/lexiread.koplugin/releases/tag/v0.7.2)
· [Get the latest stable release, v0.7.1](https://github.com/thaiphucc/lexiread.koplugin/releases/tag/v0.7.1).

<p align="center">
  <img src="docs/showcase/word-wise.png" alt="A page of Alice's Adventures in Wonderland with an underline below melancholy and the short gloss sad and gloomy" width="420">
</p>

## Reasons to use LexiRead

LexiRead helps English learners keep reading while their vocabulary grows.

- **Decide how much help you need.** Choose a lookup threshold, hint position
  and spacing. Or choose automatic hints for academic, technical or
  subject-specific words before you have looked them up.
- **Review the word with its story.** A profile keeps a definition and a saved
  passage. Lookup history includes the chapter, timestamp and a way back to
  the passage when a locator is available.
- **Learn at your own pace.** Set daily limits, review order, recall mode and
  scheduling preferences. LexiRead uses native KOReader screens and controls.
- **Keep your reading on your reader.** Hints, saved words and offline reviews
  work without an account. Your vocabulary and settings stay outside the
  plugin directory so they survive updates.

## Meet a word in context

With lookup-based hints, LexiRead marks a word after it meets your lookup
threshold and shows a complete short gloss above or below it. You can choose a
threshold of 1, 2, 3, 5 or 10 lookups. The default is three.

Automatic hints offer help before the first lookup. Choose Rare academic
words, Balanced or Broader support. Special controls include technical terms,
subject-specific terms and Academic Word List priority. Automatic hints do not
add a lookup or review card until you tap one. An intentional tap opens the
dictionary and records one lookup in KOReader's local dictionary mode.

The glossary works offline. Select it, an installed KOReader dictionary or no
hint source under **Word Wise → Definition dictionary**. You can also change
the hint appearance and open **Word Wise → Definitions on page → Line spacing
for this book** to adjust KOReader's native line spacing for the current book.

<p align="center">
  <img src="docs/showcase/auto-hint.png" alt="A short gloss eager to learn or know more appears above curious in Alice's Adventures in Wonderland" width="420">
</p>

Every screenshot in this README shows *Alice's Adventures in Wonderland*
(Project Gutenberg) in KOReader on the desktop runtime.

## Keep the vocabulary you meet

Hold a word for the native KOReader dictionary popup, then open its LexiRead
profile or update its learning status. Profiles show a saved definition,
learning status, lookup count, book count and the latest saved passage.
Lookup history carries the chapter and timestamp when those details are
available, and can reopen the original passage if its locator is usable.

**My words** offers search, learning-status filters and several sort orders.
**This book** summarizes the current book's lookups, unique words, repeated
lookups and chapter breakdown. Use an enabled English-English StarDict
dictionary for full dictionary entries; the bundled LexiRead glossary only
provides short hints.

<p align="center">
  <img src="docs/showcase/profile.png" alt="A word profile with learning status, lookup and book counts, definition, and a reading passage" width="320">
</p>

## Review without losing the passage

The offline review queue uses FSRS-6 scheduling. Grade words with Again, Hard,
Good or Easy. The answer view can include a definition, saved reading context,
an optional gloss and the source dictionary. Again/Hard/Good/Easy interval
previews follow your settings.

Set the number of new cards per day, daily start time, review order and session
length. You can choose Show answer or Recall first, adjust retention and
scheduling, configure Again delay, and turn undo on or off. Long-press help
explains review screens and settings. On classic Menu screens, existing hold
actions stay available as explicit buttons.

<p align="center">
  <img src="docs/showcase/review.png" alt="A review answer for melancholy with a detailed dictionary definition and Again, Hard, Good and Easy buttons" width="320">
</p>

## Check that it fits your reading

LexiRead is built for English learners who read English books in KOReader.

- Inline hints need a paginated, single-page EPUB. Scroll view and two-page
  layouts do not display the LexiRead overlay.
- The bundled glossary provides English short hints, not translations or
  complete dictionary entries. Automatic hint selection uses English
  frequency and subject metadata.
- Full lookup comes from your enabled KOReader dictionaries. In external
  dictionary mode, choose KOReader's local dictionary mode for inline lookups.
- Device compatibility is limited to configurations actually tested. A
  screenshot proves the rendered configuration, not every physical E Ink
  device or reader host.
- There is no cross-device vocabulary sync or remote reading-history storage.

## Install

1. Download `lexiread.koplugin.zip` from your chosen release channel:
   [v0.7.2 Beta](https://github.com/thaiphucc/lexiread.koplugin/releases/tag/v0.7.2)
   or [v0.7.1 stable](https://github.com/thaiphucc/lexiread.koplugin/releases/tag/v0.7.1).
   This README describes v0.7.2 Beta. The beta version is a prerelease.
2. Unzip the file. Copy `lexiread.koplugin` into KOReader's `plugins`
   directory, with `main.lua` and `_meta.lua` directly inside the plugin
   directory.
3. Restart KOReader and open a paginated, single-page EPUB.
4. Open **Tools → LexiRead**. The bundled glossary is selected by default.

If you are upgrading from v0.6.0 or v0.6.1, use the manual installation above.
Those versions can get stuck while downloading an update.

## Updates

Open **Tools → LexiRead → About and updates → Check for updates**. Update
checks are optional and manual by default; you can instead allow one check per
book-open day. They use GitHub's stable releases and do not install beta
prereleases.

A download starts only when you choose **Download and install**. LexiRead
verifies the package checksum and contents, backs up the plugin and vocabulary
database, and restores the plugin if replacement fails. **Restart now** applies
the new version. **Restart later** keeps the current version active until you
restart.

## Data and dictionary sources

Vocabulary, definitions, lookup history, review state and settings are stored
outside the plugin directory. LexiRead has no account, vocabulary upload,
telemetry or background polling. Network access is needed when you check for
or download an update.

The built-in glossary has **37,349 short English entries**. Its provenance,
attribution and license caveats are documented in
[HINTS-LICENSE.md](lexiread.koplugin/HINTS-LICENSE.md). The separate automatic
hint index contains frequency, communication, academic and subject labels,
not Longman definitions, examples, audio or images. Its distribution terms are
in [METADATA-PROVENANCE.md](lexiread.koplugin/lexiread/reference-licenses/METADATA-PROVENANCE.md).

## Documentation

- [Automatic hints and metadata policy](docs/auto-hints.md)
- [Review settings](docs/review.md)
- [Dictionary and glossary sources](docs/dictionaries.md)
- [Update verification and recovery](docs/updater.md)
- [Jump Back](docs/jump-back.md)

## License

LexiRead's Lua source is licensed under [AGPL-3.0-or-later](LICENSE). Bundled
glossaries and metadata have separate notices in the files linked above.
