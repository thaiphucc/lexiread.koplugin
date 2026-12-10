# LexiRead for KOReader

LexiRead helps you learn English words while reading. It keeps short definitions
close to the page, remembers where you met each word, and schedules offline
reviews when you want them. Your vocabulary and reading history stay on your
device.

Release **v0.7.2** for KOReader 2026.07.1.

<p align="center">
  <img src="docs/showcase/word-wise.png" alt="Word Wise hint for melancholy in Alice's Adventures in Wonderland" width="420">
</p>

## Read first

- **Word Wise hints.** After a word reaches your lookup threshold, LexiRead
  shows a short gloss above or below it. Choose the position, hint spacing,
  underline style, and definition source.
- **Room between lines.** Use **Word Wise → Definitions on page → Line
  spacing for this book** to make space for hints. This is KOReader's native
  line spacing setting for the open book.
- **Automatic hints.** LexiRead can help with useful words before you have
  looked them up. Independent L2, CEFR, word-frequency, and Open English
  WordNet labels choose which words are worth showing. A small caret points
  from a visible hint to its word. Tapping the gloss records a lookup.
- **A real dictionary behind every word.** Hold a word for the full entry from
  your installed dictionaries. For exact-case entries such as May, the popup
  puts the corresponding bundled meaning first and keeps the dictionary
  entries available. The popup keeps LexiRead actions for marking a
  word known or opening its profile.

The built-in glossary works offline. You can instead use an installed English
StarDict dictionary for native lookup and saved definitions.

<p align="center">
  <img src="docs/showcase/auto-hint.png" alt="Automatic hint for curious in Alice's Adventures in Wonderland" width="420">
</p>

All screenshots show *Alice's Adventures in Wonderland* (Project Gutenberg)
read in KOReader 2026.07.1, not a mockup.

## Remember the word, not just the count

A word profile brings together the information that helps you recognise it
later:

- the saved short definition;
- the sentence and chapter where you read it;
- learning status, lookup count and books;
- lookup history, with a direct jump back to the saved reading position.

<p align="center">
  <img src="docs/showcase/popup.png" alt="LexiRead actions in the KOReader dictionary popup" width="300">
  <img src="docs/showcase/profile.png" alt="Word profile with definition and reading context" width="300">
</p>

<p align="center">
  <img src="docs/showcase/history.png" alt="Lookup history for a word in Alice's Adventures in Wonderland" width="300">
  <img src="docs/showcase/this-book.png" alt="This book's lookup report" width="300">
</p>

## Review without leaving KOReader

Review opens a list of words that are due. Select a word to see its definition
and reading context, then grade it. FSRS-6 schedules the next review, and the
buttons show the next interval before you choose.

- **Again / Hard / Good / Easy** with interval previews.
- **Review settings** for daily new-word limits, review order, answer
  dictionary and content, recall-first cards, target retention, maximum
  interval, Again delay, undo depth, and interval labels.
- **Undo last grade** restores the previous scheduling state.
- **Back to Review** preserves the session; **Close** ends it.
- A daily new-card limit is shown separately from an empty queue.
- **Long-press help** on menu rows, word lists, and review cards explains each
  action without leaving the current screen.

<p align="center">
  <img src="docs/showcase/review-list.png" alt="Review list with a due word" width="300">
  <img src="docs/showcase/review.png" alt="Review answer with definition and grade intervals" width="300">
</p>

<p align="center">
  <img src="docs/showcase/review-undo.png" alt="Undo the most recent review grade" width="300">
</p>

## Keep the library useful

**My words** is a searchable, filterable list of the words you have saved.
**This book** is a read-only report of lookups in the current book. Neither
screen asks you to manage LexiRead instead of reading.

<p align="center">
  <img src="docs/showcase/library.png" alt="My words with search, filter and sort" width="300">
  <img src="docs/showcase/settings.png" alt="Word Wise and automatic hint settings" width="300">
</p>

## Install

1. Download `lexiread.koplugin.zip` from the
   [latest release](https://github.com/thaiphucc/lexiread.koplugin/releases/latest).
2. Unzip it and copy the `lexiread.koplugin` folder into KOReader's `plugins`
   directory. The folder must contain `main.lua` and `_meta.lua`.
3. Restart KOReader and open a paginated EPUB.
4. Open **Tools → LexiRead**. The bundled glossary is selected by default.

LexiRead's inline overlay works in EPUBs in paginated, single-page view.
Lookups, profiles, My words and Review also work with other document formats
that KOReader can open.

## Updates without a cable

Open **Tools → LexiRead → About and updates → Check for updates** to see the
latest stable release, its notes, and its size. LexiRead downloads only when
you choose **Download and install**.

If you are upgrading from v0.6.0 or v0.6.1, use the manual installation above.
Those releases can get stuck while downloading an update.

The package is checked against its published SHA-256 checksum and inspected
before installation. LexiRead stages the update, backs up the current plugin
and vocabulary database, and restores the plugin if replacement fails. You can
choose **Restart now** or **Restart later**. New Lua code becomes active only
after KOReader restarts.

Update checks are optional, manual by default, and use the official GitHub
release feed. There is no telemetry, vocabulary upload, account, or background
polling.

<p align="center">
  <img src="docs/showcase/about-updates.png" alt="About and updates in LexiRead" width="320">
</p>

## Data and offline use

- Vocabulary, definitions, lookup history, FSRS state, review history, and
  settings are stored outside the plugin directory and are preserved during
  updates.
- The bundled hint glossary has **53,636 short entries**. Automatic-hint
  selection uses a separate label index of **55,947 headwords** and
  **88,992 forms**, built from L2, CEFR-J/Octanove, wordfreq, and Open English
  WordNet. It contains no Longman definitions, examples, audio, or images.
- If a word or gloss is missing or circular, LexiRead shows no hint rather than
  a definition that only repeats the word's own base form.
- A hint is shown only when it fits on the page; the layout never truncates it.
- Physical E Ink contrast, ghosting, touch accuracy, and battery behavior still
  require device testing. Current verification uses KOReader's desktop runtime.

## Documentation

- [Automatic hints and metadata policy](docs/auto-hints.md)
- [Review settings](docs/review.md)
- [Dictionary and glossary sources](docs/dictionaries.md)
- [Update verification and recovery](docs/updater.md)
- [Jump Back](docs/jump-back.md)

## License

LexiRead is licensed under [AGPL-3.0-or-later](LICENSE). The bundled hint
glossary is documented in [HINTS-LICENSE.md](lexiread.koplugin/HINTS-LICENSE.md).
The word-label sources and licenses are documented separately in
[WORD-LABELS-PROVENANCE.md](lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md).
Those labels are not covered by the plugin code license.
