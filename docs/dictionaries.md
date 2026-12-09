# English–English dictionary matrix

LexiRead bundles a small offline hint glossary, not a full dictionary. Native dictionary lookup uses an installed StarDict source; the Windows matrix uses generated fixtures plus one real, downloadable StarDict source.

## Bundled hint glossary

`lexiread.koplugin/lexiread-hints.db` has 54,665 entries and is the default Word Wise source. It is resolved relative to the installed plugin module so it works after updates. It is stored and packaged as binary data, never line-ending normalized.

The baseline comes from the open `wordwise.koplugin` glossary builder: Open English WordNet 2024 lemmas, project-written short glosses, and build-time frequency bands. LexiRead batches 01 through 08 add 7,760 entries and make 216 repair decisions. Batch 04 repairs 19 circular definitions. Batch 05 adds 46 pilot entries. Batch 06 adds 7,708 catalog-expansion entries selected from Open English WordNet 2025, English Wiktionary via Kaikki, the preserved research lexicon, and original LexiRead paraphrases. Batch 07 repairs four manner-frame glosses; batch 08 repairs five act-of/condition-frame glosses. The runtime also rejects a circular gloss if one is present in a stale database. The 7,708 new hints have 7,408 at 1-40 characters and 300 at 41-50 characters, with none over 50; the hard validator cap remains 72 characters.

The external Longman LDOCE6 catalog contains 52,747 public lexical entries plus 95,162 internal resources and 2 alternate-file FAQ pages. Longman is a local editorial reference for sense selection and ordering only. No Longman definition, example, audio, image, or entry text is copied into the plugin or the runtime DB. The public catalog has a terminal status for every exact entry: direct hints, merged runtime keys, catalog-only redirects, needs-runtime-support entries, and documented rejects. The catalog is a development artifact and is not packaged.

No Kindle/Amazon/Merriam-Webster corpus is included. The personal-use Kindle converter is not the source of this file. Shorter Oxford is a style reference only; no commercial entry text is copied.

See [HINTS-LICENSE.md](../lexiread.koplugin/HINTS-LICENSE.md) and the preserved OEWN/Princeton/CC notices under `lexiread.koplugin/lexiread/reference-licenses/`. The notice distinguishes the fork's CC BY-SA 4.0 compilation/repairs from the base dictionary's less explicitly documented provenance.

## Sources exercised

| Source | Release / package | Format | Licence | Evidence |
| --- | --- | --- | --- | --- |
| LexiRead Test English | generated test fixture | StarDict `m` (plain) | test data | synthetic fixture |
| LexiRead Test HTML | generated test fixture | StarDict `h` (HTML) | test data | synthetic fixture |
| GNU GCIDE Test | Ubuntu 24.04 `dict-gcide` 0.48.5+nmu2, sampled test fixture | StarDict `m` (plain) | GPL-2.0-or-later (GCIDE) | 9-entry sample from the installed dictd data |
| Princeton WordNet Test | Ubuntu 24.04 `dict-wn` 1:3.0-37, sampled test fixture | StarDict `m` (plain) | WordNet 3.0 | 11-entry sample from the installed dictd data |
| en-en | `koreader-dicts` v1.3.0, built 2026-09-11, 815,066 entries | StarDict `h` (HTML) | CC-BY-SA-4.0; WordNet 3.0 and Wiktionary attribution | full dictionary |

The real source is pinned by `tools/fetch_dictionary.py`:

- Release: <https://github.com/DanielGregorini/koreader-dicts/releases/tag/v1.3.0>
- Asset: <https://github.com/DanielGregorini/koreader-dicts/releases/download/v1.3.0/en-en.zip>
- SHA-256: `142327769b0f4e2cd0e442a826bc6e561e5246a7796934ff23618c1c6984ab3c`
- Size: 91,941,511 bytes
- Data sources: Princeton WordNet 3.0 (`pwn30`) and English Wiktionary via kaikki.org (`wikt-en-def`)
- Licence text: `ATTRIBUTION` and `LICENSE` inside the archive

~~~sh
python tools/fetch_dictionary.py          # download and verify
python tools/fetch_dictionary.py --check  # verify the recorded source
~~~

The archive and extracted dictionary live under the git-ignored `.lexiread-local/dicts/en-en/`. Do not add them to the plugin ZIP.

Shorter Oxford was not used as a StarDict source. Longman LDOCE6 was used as a local editorial reference for the bundled hint catalog and as the source of the separate label-only automatic-hint index; no Longman definition, example, audio, image or entry text is copied or shipped. The native dictionary parser was tested against the open sources above.

## Word labels

`lexiread.koplugin/lexiread-word-labels.db` is the separate label index for automatic Word Wise hints. It contains L2, CEFR, and wordfreq bands plus OEWN aliases and topic evidence. It has no definitions, examples, audio, images or entry text. `entry_exact` preserves case-sensitive hint lookup keys, while `entry_provenance` records canonical/official origin.

The build tool, pinned inputs, source hashes, and the NC-SA decision for L2 data are in [WORD-LABELS-PROVENANCE.md](../lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md). The selection policy, density, interaction and fallback behavior are in [automatic hints](auto-hints.md). This index is not the bundled hint glossary and does not replace the native StarDict lookup.

## Tested results

The development matrix runs each source against `conundrum`, `ostensibly` and `ubiquitous`, then checks the expected gloss:

| Source | conundrum | ostensibly | ubiquitous |
| --- | --- | --- | --- |
| LexiRead Test English | A difficult problem. | Apparently true or intended. | Present almost everywhere. |
| LexiRead Test HTML | A difficult problem. | Apparently true or intended. | Present almost everywhere. |
| GNU GCIDE Test | A question to which only a conjectural answer can be made. | In an ostensible manner… | Existing or being everywhere… |
| Princeton WordNet Test | a difficult problem | from appearances alone | being present everywhere at once |
| en-en | A difficult question or riddle… | from appearances alone | being present everywhere at once |

`en-en` is the source that caught the fuzzy-neighbour bug: its first result for **ostensibly** is **ostensible**. LexiRead now prefers the exact normalized headword and only falls back to a lemma when the result is a prefix of the requested form.

## Parser contract

- Prefer the result whose `word` matches the normalized lookup; if none exist, accept a lemma that is a prefix of the requested word. Never cache a neighbouring headword.
- Extract the first usable gloss, not the pronunciation, part of speech, etymology, citation, or example.
- Treat HTML `div`, `p`, `li`, `dd` and `dt` boundaries and `br` as line breaks; strip tags and decode the entities supported by KOReader.
- Ignore bracketed etymology spans that span lines, but keep inline `[syn: ...]` blocks from WordNet-style entries.
- Do not claim a frequency ranking from the selected StarDict gloss. The first gloss is the first usable sense in the selected source, which may be archaic for GCIDE. The separate word-label index carries difficulty labels, but it is not a gloss source.
- Review displays the full saved StarDict entry, including its senses and examples. It prefers the dictionary selected under Word Wise, then KOReader's first enabled dictionary. The inline view uses a complete gloss or clause up to 72 bytes. If an old card only has a short definition, a new lookup or **Build hints from earlier lookups** can fill in the full entry.
- The overlay paints the complete hint only if it fits at one of the supported font sizes. It never truncates a hint on the page; the word mark may remain when no complete hint fits.

## Native evidence

The native probe checks the raw dictionary result, the saved Word Wise hint,
both hint positions, automatic hints, taps, the second EPUB, the profile
timeline, This book, the vocabulary library, and Review/grade. Screenshots are
kept in the development workspace.

The test harness is not included in the public source distribution.
