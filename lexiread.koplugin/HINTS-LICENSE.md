# LexiRead hint glossary: provenance and terms

`lexiread-hints.db` is a compact English gloss glossary used only for inline
Word Wise hints. It is not a full dictionary and is not used for the native
KOReader dictionary popup except when an exact-case entry supplies a
case-specific meaning; native dictionary entries remain available alongside
that result.

This build contains **53,636 entries** across 37,032 canonical glossary entries
and 16,604 official additions. `entry_exact` preserves exact key case, while
`entry_provenance` records canonical or official origin. The baseline is the
open `wordwise.koplugin` glossary (29,589 entries), preserved through the
asxelot upstream project and the thaiphucc fork snapshot. Its builder describes:

- Open English WordNet 2024 lemmas, distributed under CC BY 4.0 with the
  Princeton WordNet notice;
- short glosses written for the Word Wise project; and
- frequency-derived difficulty bands produced at build time.

Batches 01 through 08 add 7,760 entries and make 216 repair decisions covering
derivational and exact-word circular definitions, part-of-speech errors,
truncated quotations, and expansion candidates that used only a base form.
Batch 07 repaired four manner-frame glosses and batch 08 repaired five
act-of/condition-frame glosses. The runtime also rejects a circular gloss if
one is encountered in a stale database.
The catalog expansion uses Open English WordNet 2025, English Wiktionary via
Kaikki (dump dated 2026-10-01), the preserved research lexicon, and original
LexiRead paraphrases. The workspace ledger records editorial sense references.
Official entries retain per-row references in `entry_provenance`. Longman
references identify the senses consulted. They establish editorial lineage
only. The review-only entry stays outside the runtime. Legacy `difficulty=0`
means unknown.

A wording audit against a user-supplied local extract of the Longman
Dictionary of Contemporary English, 6th edition, identified 1,095 entries
with exact or substantial contiguous overlap in the original 54,665-entry
build: 352 canonical and 743 official rows. The current build omits all 1,029
entries that were not replaced (317 canonical and 712 official rows). The other
66 rows keep their exact lookup key, part of speech, difficulty, and
canonical/official origin, but now use short same-part-of-speech glosses from
Open English WordNet 2025. Their `entry_provenance.source_file` names the OEWN
2025 data file and their `source_refs` record one `oewn:2025:<offset>-<pos>`
synset. All 66 glosses and offsets were checked against the pinned OEWN 2025
archive (SHA-256
`38b16326159f51853626b7d24a44c453fa88ab33f06fce5ec8fc5996d1c2be93`) and are
covered by the preserved CC BY 4.0 and Princeton notices. A rerun on both the
SQLite database and the packaged ZIP found zero matches at the audit
thresholds. The screen measures wording overlap only. The complete provenance
of retained wording is still unverified. Keep the Longman MDX files and
extraction cache local.

Automatic Word Wise hints use a separate label-only database,
`lexiread-word-labels.db`. It contains CEFR/L2/Zipf bands, OEWN topic evidence,
and unambiguous surface forms, not definitions or examples. Source attribution
and the NC-SA decision for L2/L1 data are in
`lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md`. It is not part of this
glossary and is not covered by the glossary's CC BY-SA compilation notice.

The 7,708 hints added by the expansion target 40 characters or fewer. The
final expansion batch has 7,408 hints at 1-40 characters and 300 at 41-50
characters; none exceed 50. The 72-character validator cap remains the hard
limit for historical entries. A hint is shown only when a complete gloss fits;
LexiRead never paints a truncated fragment.

Licensing is stated conservatively. The fork's source notice places its new
compilation and project-authored hint repairs under CC BY-SA 4.0, while stating
that the original base dictionary retains its existing provenance. The base
snapshot describes its glosses as project-written and freely redistributable,
but does not include a separate license file specifically for
`open_glosses.tsv`. LexiRead preserves that distinction and does not claim an
independently verified license chain for every base gloss.

The preserved notices are in `lexiread/reference-licenses/`:

- `OEWN-LICENSE.md` and `Princeton-WNDB-LICENSE.txt` for Open English WordNet;
- `CC-BY-SA-4.0.txt` for the fork compilation and LexiRead-authored repairs.

English Wiktionary text is available under CC BY-SA 4.0 and GFDL. Attribute
English Wiktionary contributors and Kaikki/Wiktextract. Derivatives retain the
applicable share-alike terms. The CC BY-SA 4.0 text is preserved in
`lexiread/reference-licenses/CC-BY-SA-4.0.txt`.

The plugin's Lua source remains AGPL-3.0-or-later.

Upstream references:

- https://github.com/asxelot/wordwise.koplugin (open glossary builder and glosses)
- https://github.com/thaiphucc/wordwise.koplugin (fork compilation and repairs)
- https://github.com/globalwordnet/english-wordnet/releases/tag/2025-edition
- https://wordnet.princeton.edu/
- https://kaikki.org/dictionary/English/

The local wording audit accepts either the SQLite glossary or the installable
ZIP. Run it with an authorized private `entries.jsonl` extract as described
in [the dictionary documentation](../docs/dictionaries.md#bundled-hint-glossary).

The glossary is generated data, not a claim that a gloss selects the correct
sense in every context. Semantic review remains necessary. LexiRead shows no
inline hint when a word is absent or the complete gloss does not fit, rather
than inventing or truncating one.
