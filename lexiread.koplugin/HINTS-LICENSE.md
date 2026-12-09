# LexiRead hint glossary: provenance and terms

`lexiread-hints.db` is a compact English gloss glossary used only for inline
Word Wise hints. It is not a full dictionary and is not used for the native
KOReader dictionary popup.

This build contains 29,595 single-word entries. The baseline is the open
`wordwise.koplugin` glossary (29,589 entries), preserved through the
asxelot upstream project and the thaiphucc fork snapshot. Its builder describes:

- Open English WordNet 2024 lemmas, distributed under CC BY 4.0 with the
  Princeton WordNet notice;
- short glosses written for the Word Wise project; and
- frequency-derived difficulty bands produced at build time.

The first three LexiRead batches add six common words and repair 188 entries,
including derivational and exact-word circular definitions, part-of-speech
errors, and two truncated quotations. Batch 02 replaces 82 glosses and batch 03
replaces 11 more that explained a word only through its own base form, such as
"the quality of being black" for *blackness* or "in an ostensible manner" for
*ostensibly*.
All accepted rows pass the LexiRead validator: no empty, truncated, elliptical,
headword-repeating, or self-referential glosses; at most 72 characters; one
lowercase ASCII headword.

No Kindle, Amazon, or Merriam-Webster corpus is included. The separate
personal-use Kindle converter in `wordwise.koplugin` is not the source of this
file. No Shorter Oxford, Longman, or other commercial dictionary text is copied
into this glossary.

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

The plugin's Lua source remains AGPL-3.0-or-later.

Upstream references:

- https://github.com/asxelot/wordwise.koplugin (open glossary builder and glosses)
- https://github.com/thaiphucc/wordwise.koplugin (fork compilation and repairs)
- https://github.com/globalwordnet/english-wordnet/releases/tag/2024-edition
- https://wordnet.princeton.edu/

The glossary is generated data, not a claim that a gloss selects the correct
sense in every context. LexiRead shows no inline hint when a word is absent or
the complete gloss does not fit, rather than inventing or truncating one.
