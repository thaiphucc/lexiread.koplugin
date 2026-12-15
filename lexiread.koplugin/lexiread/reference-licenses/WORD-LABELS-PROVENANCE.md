# Word-label database provenance

`lexiread-word-labels.db` supplies only difficulty bands, independent topic
flags, and surface-form aliases for automatic Word Wise hints. It contains no
definitions, examples, Longman W/S or AWL labels, or dictionary entry text.
Glosses come from the separate `lexiread-hints.db` source. The plugin Lua code
remains AGPL-3.0-or-later.

## Sources

| Input | Version / source | SHA-256 of pinned input |
| --- | --- | --- |
| CEFR-J vocabulary profile 1.5 | <https://github.com/openlanguageprofiles/olp-en-cefrj> | `b0dd3c635f1c9a4fdf1490c7e5b7c48e8bbe55b652ad0c9860a95f98e10ae498` |
| Octanove C1/C2 profile 1.0 | <https://github.com/openlanguageprofiles/olp-en-cefrj> | `18c33a407f2f89f7b8de9671c6d45fe3ea0bce45e7d2d7dcaab48d73e0f7b380` |
| wordfreq 3.1.1 | <https://github.com/rspeer/wordfreq> | `4b1c6ecffc6198be3396d5cf871c4423ca71c907c231348d352dd54d62b97473` |
| Open English WordNet 2025 | <https://en-word.net/> | `38b16326159f51853626b7d24a44c453fa88ab33f06fce5ec8fc5996d1c2be93` |
| Brysbaert et al. L2 word levels | OSF `gakre`, <https://osf.io/gakre> | `4c0cf03820b4d691921254f25f2ac7ad7a9b30965b2cf88d311cb24578712108` |
| Brysbaert et al. L2/L1 prevalence | OSF `c3m4e`, <https://osf.io/c3m4e> | `9971b318a0c5a7aaf7a0e92350e445f74e2dd2aba4728d2a86439169b1b0e33d` |

The builder verifies the exact input bytes before parsing. It does not download
at plugin runtime. `tools/word_label_sources.json` is the authoritative URL and
hash list. The build-time-only parser dependency is `msgpack==1.1.2`; the
runtime uses KOReader's bundled SQLite.

## Terms and attribution

- CEFR-J vocabulary profile: copyright Tono Laboratory, Tokyo University of
  Foreign Studies. The OLP terms permit research and commercial use with
  citation. Cite Yukio Tono's CEFR-J Wordlist Version 1.5 as listed in the
  [OLP terms](https://github.com/openlanguageprofiles/olp-en-cefrj#terms-of-use).
- Octanove Vocabulary Profile for C1/C2: CC BY-SA 4.0. The preserved license
  text is `CC-BY-SA-4.0.txt`.
- Open English WordNet: CC BY 4.0, with the Princeton WordNet notice. Preserved
  notices are `OEWN-LICENSE.md` and `Princeton-WNDB-LICENSE.txt`.
- wordfreq: copyright Robyn Speer, Apache-2.0. Its data includes CC BY-SA 4.0
  sources and SUBTLEX lists. Crediting Robyn Speer by that name and crediting
  the SUBTLEX authors is required by the
  [wordfreq NOTICE](https://github.com/rspeer/wordfreq/blob/master/NOTICE.md).
  Google Books Ngram, Leeds Internet Corpus, Wikipedia, ParaCrawl, OPUS
  OpenSubtitles, and SUBTLEX attribution follows that notice.
- L2 word levels and prevalence: Marc Brysbaert, Emmanuel Keuleers and Paweł
  Mandera, "Which words do English non-native speakers know? New supernational
  levels based on yes/no decision", *Second Language Research* (2021),
  DOI [10.1177/0267658320934526](https://doi.org/10.1177/0267658320934526),
  OSF `gakre`. The OSF project is CC BY-NC-SA 4.0.
- L1 prevalence comparison: Marc Brysbaert, Paweł Mandera, Samantha F.
  McCormick and Emmanuel Keuleers, "Word prevalence norms for 62,000 English
  lemmas", *Behavior Research Methods* 51 (2019), 467-479,
  DOI [10.1007/s13428-018-1077-9](https://doi.org/10.1007/s13428-018-1077-9),
  OSF `g4xrt`. The OSF project is CC BY-NC-SA 4.0.

The project owner has authorized use of the NC-licensed L2/L1 data for this
open-source learning aid. That decision does not relicense the source data or
change its NC-SA terms. The derived per-word L2/L1 fields in the labels DB carry
the same NC-SA obligations. Raw workbooks and per-word exports stay outside the
source tree. A distributor that cannot accept those terms must remove the
labels DB; automatic hints then stay off while manual hints, StarDict, and
Review continue to work.

## Hint-selection experiment artifacts

The experimental word-hint selection work adds separate local artifacts under
`.lexiread-local/word-hint/`: captured sentences, reader annotations, per-word
scores, and backups. They are local working data, not part of the plugin
source or release ZIP. The Project Gutenberg EPUBs used for local sampling are
subject to their own terms at the point of use and are never redistributed.

The current authorization to distribute the labels DB does not automatically
extend to every new artifact. Before any shared preset or experimental build is
distributed:

- the artifact must contain only code, synthetic fixtures, aggregate reports,
  and versioned model coefficients with no word, sentence, book passage, or
  reader identifier;
- aggregate reports must disclose that labels came from one reader when that
  is the case and must keep the retained-hint and uncertainty limits visible;
- the distributor must record that the coefficients and any new derived fields
  do not relicense the NC-SA source data and that recipients remain bound by
  the source terms;
- model coefficients must be reviewed against this provenance file and the
  terms in `docs/auto-hints.md` before inclusion in a package.

## Derived policy

Bands are editorial reading-aid thresholds, not CEFR claims. L2 accuracy is a
sample recognition rate, not a measure of understanding. L2 levels 1-20 and L1
accuracy are retained for comparison and are not mixed into the band. See
[docs/auto-hints.md](../../../docs/auto-hints.md) for the current policy and
migration rules.
