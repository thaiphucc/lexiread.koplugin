# Automatic Word Wise hints

LexiRead can show a short gloss after repeated lookups, when the reader asks
for a hint, or automatically from independent word labels. The lookup threshold
still controls word marks and review-card creation. Tapping a hint records one
lookup and opens the dictionary; painting a hint changes nothing.

## User model

| Action | Lookup count | Word mark | Review card |
| --- | --- | --- | --- |
| Automatic hint is displayed | unchanged | none | none |
| Automatic hint is tapped | +1 | governed by the threshold | governed by the threshold |
| Word is held for a dictionary lookup | +1 | governed by the threshold | governed by the threshold |
| Reader selects **I don't know this word** | unchanged | enabled with the manual hint | governed by the threshold |
| Word is marked known or hidden | unchanged | suppressed | suppressed |

The reader can ignore a hint, tap it for the full dictionary, or wait until the
normal lookup threshold makes the word a marked, reviewable vocabulary item.

## Settings

Settings live under **Tools > LexiRead > Word Wise > Automatic hints**.

| Key | Default | Meaning |
| --- | --- | --- |
| `auto_hints` | on | Master switch for automatic hints |
| `auto_hint_min_band` | `Advanced` (index 5) | Minimum band: A1, A2, B1, B2, Advanced, or Most difficult |
| `auto_hint_include_specialist` | on | Allow words with OEWN topic evidence at or above the band threshold |
| `auto_line_density` | 2 | Number of automatic hints allowed per line when space permits: 1, 2, or 3 |
| `auto_hint_selection` | `Off` (index 1) | Experimental word-selection profile: Off, Experimental profile, or Custom profile. Off disables only the profile; the standard rules stay in effect. |

The controls are disabled when Word Wise is off, the definition source is
empty, or the word-label database is missing or has an unsupported schema. They
use the native LexiRead submenu, not a separate settings dialog. The Word
selection row has long-press help and stores an option index resolved through
`Navigation.option("auto_hint_selection", index).value`.

## Experimental word-selection profile

`lexiread.koplugin/lexiread/hint_selection.lua` adds an optional, off-by-default
selection model. Every existing precondition remains mandatory in every mode:
`AutoHints.classify`, Word difficulty, Specialist topics, Known/Hidden, case
hints, missing labels, layout limits, and usable glossary definitions. A model
may only filter or re-rank surviving candidates; it cannot admit a word below
the chosen difficulty or bypass a missing short definition, and it never
changes the displayed definition, lookup counts, marks, or review cards.

The profile is a small versioned JSON file loaded from KOReader's settings
directory (`lexiread-hint-preset.json` for Experimental, or
`lexiread-hint-profile.json` for Custom). Validation checks file size, schema,
compatible feature order, finite coefficients, positive scales, a bounded
threshold and unknown keys. A missing or broken profile reports a clear message
and falls back to the standard rules without a crash. Changing the setting or
profile refreshes the overlay and its resolved candidate cache.

The logistic profile uses only label evidence already returned by the existing
label point query: difficulty band, effective Zipf frequency, CEFR, L2
recognition rate, L2 sample size, specialist topic and missing-data flags. Form
evidence overrides canonical entry evidence when the database has it. Scores
rank automatic candidates; equal scores keep the previous band, specialist and
token order. No word list, score table or extra SQL query per word is loaded at
runtime. Training, local annotation, offline coverage scoring and same-page
evaluation live in `tools/hint_selection/`, with privacy and workflow details
in [its README](../tools/hint_selection/README.md).

The shared Experimental preset is not included in the package until the
retention, precision, privacy and NC-SA licensing gates pass; until then the
Custom profile path supports personal experiments only.

### Migration

A valid `auto_hint_min_band` index wins. If it is absent, the old
`auto_hint_density` value maps as follows and is not rewritten during reading:

| Old `auto_hint_density` | New band |
| --- | --- |
| 1 | `Most difficult` (6) |
| 2 | `Advanced` (5) |
| 3 | `B2 and harder` (4) |
| nil or invalid | `Advanced` (5) |

The old technical, subject, and AWL toggles do not influence the new policy.
The menu, summary, and runtime all use the same resolver. Settings are stored
as option indexes; `Navigation.option(key, index).value` resolves the concrete
band or line count.

## Label source

`lexiread.koplugin/lexiread-word-labels.db` is a read-only, label-only database
built by `tools/build_word_labels.py` from pinned sources:

- L2 prevalence from Brysbaert et al. (OSF `c3m4e`), with L2 levels from OSF
  `w47r2` retained for comparison;
- CEFR-J 1.5 and Octanove 1.0;
- wordfreq 3.1.1;
- Open English WordNet 2025 for exact headwords, POS-specific exception forms,
  Morphy aliases, and topic evidence.

The database has no definitions, examples, Longman W/S/AWL labels, or source
workbooks. `lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md` records the
pinned URLs, hashes, citations, licenses, and the authorized use of NC-SA data.
Glosses come from `lexiread-hints.db`, never from the label database.

### Alias rules

An exact headword wins. Otherwise the builder considers noun, verb, adjective,
and adverb exceptions by POS, applying Morphy only to POS entries without an
exception. All candidate POS results are unioned. An alias is written only when
exactly one OEWN/CEFR canonical remains. There is no adverb suffix rule.

For example, `insulated` resolves to `insulate`, while `refutation` remains an
independent noun. `definitives` is not written because it has no unambiguous
canonical. Alias labels inherit canonical CEFR, topic, and L2 data when the
surface has no reliable L2 record. Effective Zipf is the maximum of surface and
canonical values when both exist, so an unusual inflected tail cannot lower the
band. `forms.zipf_x100` preserves the original surface frequency.

## Band policy

`assign_band` is the single implementation used by the builder and the audit.
It returns no label rather than assuming C2.

1. With L2 `nobs >= 100`, use L2 accuracy directly and set basis `l2`. If the
   word independently has CEFR B2 or lower and the L2 band is advanced, cap it
   at the CEFR level. This prevents one L2 result from promoting a common word
   to advanced, while preserving the approved L2 bands for non-advanced words.
2. Without reliable L2, use CEFR. For CEFR C1/C2 with Zipf at least 4.50, use
   the Zipf band with basis `common_guard`; this avoids letting one advanced
   sense determine the whole word. Otherwise use the CEFR band.
3. Without reliable L2 or CEFR, use Zipf and basis `zipf`.
4. Without any label, write no entry and no hint.

| Band | Menu | L2 accuracy | CEFR fallback | Zipf fallback |
| ---: | --- | --- | --- | --- |
| 1 | A1 and harder | >= 0.995 | A1 | >= 5.00 |
| 2 | A2 and harder | 0.980 to <0.995 | A2 | 4.25 to <5.00 |
| 3 | B1 and harder | 0.950 to <0.980 | B1 | 3.90 to <4.25 |
| 4 | B2 and harder | 0.900 to <0.950 | B2 | 3.45 to <3.90 |
| 5 | Advanced | 0.700 to <0.900 | C1 | 2.60 to <3.45 |
| 6 | Most difficult | <0.700 | C2 | <2.60 |

The default is band 5. The 3.45 Zipf split is the selected editorial cutoff;
340 and 350 were also tested on holdout A. L2 accuracy describes recognition in
a research sample, not understanding or CEFR membership. L2 level and L1
accuracy are comparison data only. Specialist labels never raise a band.

### Verified examples

| Word | Basis | Band | Result at default |
| --- | --- | ---: | --- |
| insulate | L2 0.8706 | 5 | eligible |
| insulated | L2 0.8467 | 5 | eligible, canonical `insulate` |
| obstinate | L2 0.6547 | 6 | eligible |
| conundrum | L2 0.4660 | 6 | eligible |
| refutation | L2 0.4783 | 6 | eligible, specialist |
| ubiquitous | L2 0.5565 | 6 | eligible |
| bang | L2 0.9302 | 4 | below threshold |
| evolution | L2 0.9834 | 2 | below threshold |
| briefly | L2 0.9067 | 4 | below threshold |
| proof / formula | L2 0.9683 | 3 | below threshold |
| emotional | L2 0.9923 | 2 | below threshold |
| core | L2 0.9258 | 4 | below threshold |

## Selection and ranking

`AutoHints.classify(row, settings)` returns true only when the row has a band,
the band meets `min_band`, and specialist words are allowed. It does not use
word length, AWL, WordWise, Longman labels, or a weighted score.

`buildAutoHints` loads the labels handle once, excludes known/hidden words
before lookup, and resolves only scanned surfaces. Missing labels, a missing
DB, or a schema/version failure disables automatic hints while manual hints,
StarDict, and Review continue. SQL errors are logged once per handle/path and
are not treated as ordinary misses.

The overlay scans up to 1,400 words, keeps at most 64 manual marks, and defers
automatic geometry until a candidate has a valid gloss and is at least eight
tokens from the previous automatic candidate. Automatic candidates are ranked
by band descending, specialist descending, then token order. At most 64
automatic geometries are evaluated per page; a failed fit does not consume the
remaining candidate budget.

Manual hints are laid out first and always win over an automatic candidate for
the same word. The default permits two automatic hints on a visual line when
they fit; the setting can change this to one or three. Automatic hints may use
the opposite side of the word when the preferred side is occupied; manual
hints keep the configured side. No hint is painted if a complete gloss cannot
fit. Hit areas exist only for painted hints.

## Hint text and interaction

The resolver tries the selected dictionary's exact saved hint, then its
canonical alias, and then the bundled glossary. It never calls the full
dictionary during paint and never paints a truncated fragment. If no source
has a usable gloss, the candidate is skipped and the next candidate is tried.

`I don't know this word` uses a valid cached short definition or a matching
bundled gloss, even without labels. That request is separate from automatic
eligibility and leaves lookup count and review scheduling unchanged.

## Rendering and performance

- Hints use the native page background, ink, font, and scaling. Night mode is
  supported; color is never the only carrier of meaning.
- The caret, plain-text style, font size, spacing, and line spacing are native
  LexiRead settings.
- The labels handle keeps a 2,048-entry positive/negative cache that resets
  when full. Prepared exact and alias queries mean at most two SQL point
  lookups per cold surface. Warm page geometry does not query labels again.
- The page cache is invalidated by page position, dimensions, hint area, line
  spacing, dictionary selection, and known/hidden state. No label rebuild
  happens on page turns.

## Files

| File | Responsibility |
| --- | --- |
| `lexiread.koplugin/lexiread/word_labels.lua` | Validated read-only label handle and bounded cache |
| `lexiread.koplugin/lexiread/auto_hints.lua` | Band and specialist eligibility |
| `lexiread.koplugin/lexiread/hint_selection.lua` | Optional model profile validation, scoring and mandatory-rule wrapper |
| `lexiread.koplugin/lexiread/overlay.lua` | Deferred candidate geometry, ranking, line density, side fallback |
| `lexiread.koplugin/main.lua` | Settings resolver, migration, known/hidden filter, exact/canonical gloss |
| `lexiread.koplugin/lexiread/navigation.lua` | Native settings rows and help |
| `lexiread.koplugin/lexiread-word-labels.db` | Bands, aliases, evidence, source hashes |
| `lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md` | Sources, hashes, licenses, NC-SA decision |

## Verification

Deterministic tests cover policy boundaries, CEFR conflicts, alias ambiguity,
POS conflicts, missing/unsupported DB, cache behavior, migration, settings
callbacks, and the full-hint database. Native probes cover automatic paint,
tap counting, popup source, manual behavior, and no pre-lookup mark.

Real-book tests scan every page of seven books, including the full target
matrix. The bundled hint DB is checked row-by-row, with a report of
labels, bands, provenance, gloss availability, and cold/warm lookups. Package
checks compare the ZIP's database bytes with the source files.

## Limitations

- Bands are editorial policy, not validated CEFR measurements or a learned
  difficulty model.
- Phrase and acronym entries remain available for glossary/manual lookup but
  are not automatic token candidates in this release.
- Painting depends on available line space; a label can be eligible while a
  particular occurrence is skipped. Real-book sweeps classify these misses.
- The experimental word-selection profile is off by default and requires
  reader-specific annotations; no shared preset ships without its efficacy,
  privacy and licensing gates. It is not a WSD model and never changes which
  definition is shown.
- Automatic hints require single-page EPUB mode, matching the overlay scope.
- Emulator evidence is not physical E Ink evidence. Ghosting, refresh feel,
  touch accuracy, and hardware-key behavior still require device testing.
