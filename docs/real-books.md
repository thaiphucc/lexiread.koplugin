# Real books and multi-dictionary verification

These checks use public-domain books from Project Gutenberg and the pinned `en-en` StarDict. Nothing here is bundled in the plugin ZIP.

## Sources

| File | Book | Source | SHA-256 |
| --- | --- | --- | --- |
| `alice.epub` | Alice's Adventures in Wonderland (Lewis Carroll) | <https://www.gutenberg.org/ebooks/11>, EPUB `pg11-images.epub` | `d74d6896e5bd7507778ff22fa5503f6135cb431ef9413ce87eb1fe73060e59e2` |
| `sherlock.epub` | The Adventures of Sherlock Holmes (Arthur Conan Doyle) | <https://www.gutenberg.org/ebooks/1661>, EPUB `pg1661-images.epub` | `7ce96e074cf6ceecac49252b1c84956193839d89aded6912dfceac7d7973aad9` |

Project Gutenberg texts are public domain in the United States. The files are downloaded into the git-ignored `.lexiread-local/books/`.

~~~sh
python tools/fetch_test_books.py
python tools/fetch_test_books.py --check
~~~

## Headless matrix

`bash tests/windows.sh real-world`:

1. Extracts text from both EPUBs and asserts that every curated word actually occurs.
2. Writes 20 unique words and 9 inflected forms.
3. Rebuilds local StarDict samples from the installed Ubuntu `dict-gcide` and `dict-wn` for those words.
4. Runs every word through **en-en**, **GNU GCIDE Test** and **Princeton WordNet Test**, checking that a usable gloss is returned with no raw HTML.
5. Runs every inflected form through **en-en** to check lemma resolution.

Latest result: **69 checks passed** (20 words × 3 dictionaries + 9 inflected forms).

## Native real-book probe

~~~sh
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path \
  -- bash tests/windows.sh probe-real stock .lexiread-local/books/alice.epub curious
~~~

The runner installs the real EPUB, en-en, the plugin and `tests/real_book_probe.lua` in a disposable profile. The probe:

- finds the word in the real book and opens the native dictionary popup;
- verifies the result comes from en-en and the lookup count increments;
- verifies a Word Wise mark is painted, and a hint if the layout has room;
- taps the hint or marked word, including inside ZenOS's 600 ms post-hold window;
- saves screenshots under `.lexiread-local/ux/<profile>-real.*/`.

Verified on stock, ZenOS and SimpleUI with Alice/`curious`; stock also passed Sherlock/`evidence`.

## Scope

The native probe proves integration with real EPUB text and a real dictionary. It does not prove E Ink contrast/ghosting, physical touch accuracy, page-turn behavior beside marked words, or battery impact.
