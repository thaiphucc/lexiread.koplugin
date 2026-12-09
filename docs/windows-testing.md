# Test LexiRead on Windows

The test host uses the Linux KOReader 2026.07.1 release through WSLg. The dedicated WSL2 distribution is named **LexiRead-Test**. Test profiles are stored under **~/lexiread-test/profiles** inside that distribution. Each profile has separate books, settings and a database.

## Open the emulator on the configured Windows host

Run the following from this repository in PowerShell. KOReader opens *Alice’s Adventures in Wonderland* from Project Gutenberg in its own window.

~~~powershell
python tools/fetch_test_books.py
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh launch stock alice
~~~

Hold the left mouse button over **curious**, **garden**, or **creature** to look it up. After it reaches the threshold, move away from the dictionary popup and check the Word Wise hint or mark. Open **Tools → More tools → LexiRead** for the book’s lookups, review, and settings.

Replace **stock** with **zenos** or **simpleui** to switch UI profiles. Replace **alice** with **sherlock** for another real book or with **first** for a small fixture. The two Gutenberg books share the selected UI's real-book profile, separate from fixture books. Close one KOReader window before relaunching the same profile.

## Setup and run

Extract the verified KOReader Linux x86-64 tarball into **~/lexiread-test/install**. WSLg requires an X11-capable graphical session. The testing script invokes the bundled reader from **install/lib/koreader**. [Release assets and checksums](https://github.com/koreader/koreader/releases/expanded_assets/v2026.07.1)

Generate two test books and local dictionary fixtures. The real dictionary test reads sample entries from the Ubuntu **dict-gcide** and **dict-wn** packages directly.

~~~powershell
python tests/make_fixtures.py .lexiread-local/fixtures
python tools/fetch_dictionary.py
python tools/fetch_test_books.py
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh test
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh dictionaries
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh real-world
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh launch stock first
~~~

`tools/fetch_test_books.py` downloads Alice's Adventures in Wonderland and The Adventures of Sherlock Holmes from Project Gutenberg, verifies their SHA-256 and keeps them in `.lexiread-local/books/`. `tests/windows.sh real-world` extracts 20 real words and 9 inflected forms and checks them against en-en, GCIDE and WordNet. See [real books](real-books.md).

`tools/fetch_dictionary.py` downloads the pinned `en-en` StarDict used by the real-dictionary test into `.lexiread-local/dicts/en-en/`, verifies the SHA-256 and records its licence and sources. It is not part of the plugin ZIP. See [dictionaries](dictionaries.md) for the source list and expected glosses.

Use **launch zenos** or **launch simpleui** for their own profiles after putting the companion release ZIP in **.lexiread-local**. The compatibility targets are ZenOS **4.4.0**, ZenOS **4.4.1**, and SimpleUI **3.1.1**. Set `LEXIREAD_ZENOS_ZIP` to the 4.4.0 artifact to test that version.

Use **probe stock**, **probe zenos** and **probe simpleui** to exercise the dictionary, Word Wise overlay and native touch handlers. Add **en-en** to run against the downloaded real dictionary, or **bundled** to exercise the built-in glossary without a StarDict hint source, for example **probe stock en-en** or **probe stock bundled**. The probe creates a fresh profile each time. The runner saves screenshots and a log under **.lexiread-local/ux**.

The probe now also opens the word-profile timeline, **This book**, **My words**, the canonical LexiRead hub, **Review**, reveals a card and grades it. It also exercises native Back/Close behavior and a real Jump Back entry. The latest matrix is 01-dictionary through 13-about-updates; the log ends with `LEXIREAD NATIVE PASS`. See [the redesign](redesign.md) and [HCI audit](hci/heuristic-evaluation.md).

Run a real book through the same native UI:

~~~powershell
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe-real stock .lexiread-local/books/alice.epub curious
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe-real zenos .lexiread-local/books/alice.epub curious
~~~


## Manual reading check

1. Open **first.epub**, then **Tools → More tools → LexiRead**. The built-in glossary is the default Word Wise source; **Word Wise → Definition dictionary** can switch to an installed English–English dictionary. Hold **conundrum** three times and verify the popup's counter and the **Word profile** row.
2. Open **second.epub**. Check Word Wise above the same word, then switch its position to below. Tap the word or its hint and check that the counter increases once.
3. Tap **I already know this word**. Both reading aids disappear and the explanation appears. Repeat with **Start helping again after a lookup** enabled and disabled.
4. Open **This book's lookups** and compare the activity with the word's full history. From **Review**, tap **Show meaning**, check the interval labels, grade a card and reopen the page to check the saved schedule.
5. Repeat on the three reader configurations before testing on Kobo or Kindle. Check a small viewport, larger fonts and both screen orientations on the real reader.
6. With `en-en` selected, confirm a gloss that fits is complete, and a gloss that cannot fit is absent while its word mark and tap target remain. Check above and below positions.
