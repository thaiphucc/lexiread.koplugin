# LexiRead for KOReader

LexiRead uses the words you look up while reading to provide English definitions on the page. It remembers them across books and runs locally using your installed StarDict dictionaries.

## Install the preview

1. Unzip the release archive and copy the **lexiread.koplugin** folder into KOReader's **plugins** directory. The folder should contain **main.lua** and **_meta.lua**.
2. Restart KOReader and open a paginated EPUB.
3. Open **Tools → More tools → LexiRead → Word Wise → Hint dictionary**. Choose an installed **English–English dictionary** as the source for hints and review cards.
4. Look up an example word three times. Open another page or book containing it. LexiRead can show a short definition above the word when there is space. The threshold, position and underline are configurable.

In the dictionary popup, **Word profile · n lookups** opens the one-sheet word profile. Its first action opens the grouped lookup history, including book titles and captured sentences. **I already know this word** hides reading help across books and explains how to resume. By default, looking it up again resumes help; this is adjustable under **Word Wise**.

**This book's lookups** is a read-only report of lookup totals, distinct words, repeatedly looked-up words, chapters and lookups after marking a word known. **My words** is the vocabulary library, with Learning/Known/Hidden status in each row. **Review** opens FSRS-6 cards generated automatically when an eligible word has a local English definition; grade buttons preview the next interval. The default limit is 20 newly introduced cards per day.

**Import KOReader history** imports pre-installation records once and the row disables after success. These records carry the details KOReader logged, typically a word, date and book title. Choose **Build hints from earlier lookups** from an open book to resolve eligible words against your local dictionary.

## Scope

- Inline rendering is a preview for EPUBs in paginated, single-page view. Available space and the source definition determine whether a hint fits. Lookups and the vocabulary library also work with other document formats supported by KOReader.
- Hints use the first usable gloss from the configured dictionary. The native dictionary popup retains its detailed entries and dictionary navigation.
- LexiRead keeps its data in **settings/lexiread.sqlite3** in KOReader's data directory. Close KOReader before copying the database as a backup.
- LexiRead uses KOReader and its local StarDict engine. Install dictionaries separately. The Windows matrix exercises a real, pinned `en-en` StarDict from `koreader-dicts` v1.3.0 under CC-BY-SA-4.0; it is downloaded by `tools/fetch_dictionary.py` and is never included in the plugin release. See [dictionary evidence](docs/dictionaries.md).

## Development and releases

See [product decisions](docs/product.md), [the redesign](docs/redesign.md), [HCI audit](docs/hci/heuristic-evaluation.md), [dictionary evidence](docs/dictionaries.md), [real-book checks](docs/real-books.md) and [Windows testing](docs/windows-testing.md). Use Python 3 to build the installable archive.

~~~sh
python tools/package.py
~~~

For public distribution, name the repository **lexiread.koplugin**, add the **koreader-plugin** topic, and use a matching version tag such as **v0.4.0**. The release workflow verifies the tag and prepares **lexiread.koplugin.zip** in a draft release. The archive has one top-level plugin directory. Indexing and display filters are controlled by each catalog. [Storefront](https://github.com/ultimatejimmy/storefront.koplugin) · [App Store](https://github.com/omer-faruq/appstore.koplugin) · [KOReader Plugin Finder](https://github.com/omer-faruq/koreader-plugin-index)

Licensed under [AGPL-3.0-or-later](LICENSE).
