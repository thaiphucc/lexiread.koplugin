# Automatic Word Wise hints

LexiRead can show a short gloss after repeated lookups, when the reader asks
for a hint, or automatically based on the word's difficulty.

The lookup threshold still controls word marks and review-card creation. A
small caret points from an automatic hint to its word. Tapping the hint records
one lookup and opens the dictionary.

## User model

| Action | Lookup count | Word mark | Review card |
| --- | --- | --- | --- |
| Automatic hint is displayed | unchanged | none | none |
| Automatic hint is tapped | +1 | governed by the threshold | governed by the threshold |
| Word is held for a dictionary lookup | +1 | governed by the threshold | governed by the threshold |
| Reader selects **I don't know this word** | unchanged | enabled with the manual hint | governed by the threshold |
| Word is marked known or hidden | unchanged | suppressed | suppressed |

This keeps the reading page quiet. The reader can ignore a hint, tap it for the
full dictionary, or wait until the normal lookup threshold makes the word a
marked, reviewable vocabulary item.

## Settings

The settings live under **Tools > LexiRead > Word Wise > Automatic hints**.

| Key | Default | Meaning |
| --- | --- | --- |
| `auto_hints` | on | Master switch for automatic hints |
| `auto_hint_level` | Balanced (3) | **Word difficulty** from 1 (only hardest) to 5 (all levels) |
| `auto_hint_specialized` | Include from Rare words | How technical, subject, and academic terms enter the selection |

The old `auto_hint_density`, `auto_hint_technical`, `auto_hint_subject`, and
`auto_hint_awl` settings are migrated in memory: old density 1/2/3 maps to
levels 2/3/4, enabling a technical or subject switch maps to **Always include**,
and disabling AWL maps to **Exclude**. Existing stored values are not rewritten.

The controls stay disabled when Word Wise is off or the definition source is
empty. They do not require the Longman metadata database anymore: the bundled
hint glossary supplies the difficulty band for every hint it contains.

## Difficulty levels

`lexiread-hints.db` has a `difficulty` column for every entry. The scale is:

| Level | Reader-facing label | Meaning |
| --- | --- | --- |
| 1 | Only hardest | Rarest vocabulary |
| 2 | Rare words | Hard vocabulary |
| 3 | Balanced | Default; levels 1-3 |
| 4 | More words | Adds easier vocabulary |
| 5 | All levels | Includes everyday words |

The default **Balanced** includes levels 1-3 and excludes levels 4-5. This is
why the reported common words no longer appear at the default:

| Word | Bundled difficulty | Balanced result |
| --- | --- | --- |
| refutation | 1 | included |
| refute | 2 | included |
| insulate / insulated | 2 | included |
| bang | 4 | excluded |
| evolution | 4 | excluded |
| briefly | 5 | excluded |
| proof | 5 | excluded |
| formula | 4 | excluded |
| emotional | 5 | excluded |
| core | 5 | excluded |

A word absent from the glossary has no automatic hint. It can still get a
hint through repeated lookups or **I don't know this word**.

## Specialized vocabulary

Technical, subject-specific, and Academic Word List terms are presented as one
category instead of three independent switches:

- **Include from Rare words** (default): a specialized word is eligible once
  the selected level reaches 2.
- **Always include**: use the word's own difficulty even at level 1.
- **Exclude**: never select specialized words automatically.

The `domain_all` flag matters: a word with both general and specialized senses
is not treated as specialized. For example `proof` has law/technical senses but
also general senses, so its ordinary difficulty controls it. A word whose
senses are all technical or all subject-specific uses the specialized policy.

## Metadata and forms

`lexiread.koplugin/lexiread-metadata.db` is a label-only index built from a
local user-supplied **LDOCE6** MDX file. It contains no definitions, examples,
audio, images, or entry text.

- 32,968 headwords.
- 83,294 surface forms, including generated inflections.
- Source SHA-256: `c26037aee236dcc23043d42f893b606a8eecf5dd20725c6ebdf4c7f2b9f1d740`.
- Build tool: `tools/build_longman_metadata.py`.
- Provenance and redistribution warning:
  `lexiread.koplugin/lexiread/reference-licenses/METADATA-PROVENANCE.md`.

Metadata still resolves forms such as `insulated` to `insulate` and
`refutation` to `refute`, so the difficulty of the headword is used. It also
provides the technical/subject/AWL flags. When metadata is missing, the
bundled glossary's own difficulty still works for words it contains.

## Hint text

The hint text is always a complete, concise gloss. It is never a truncated
dictionary entry or a repeated headword.

1. If the selected definition dictionary has a saved hint for the word, use it.
2. Otherwise use the bundled learning glossary, which is available offline.
3. If neither source has a usable complete gloss, do not paint a hint. The word
   is still available through the normal dictionary lookup flow.

**I don't know this word** uses a valid cached short definition or a matching
gloss from the built-in database, even for a word without Longman metadata.
The request applies across books and reactivates a Known or Hidden word. It
leaves the lookup count and review schedule unchanged. Marking the word Known
or Hidden clears the request.

The Longman metadata database is not used to read definitions. The selected
StarDict dictionary remains the full lookup source; the bundled glossary is the
default concise source. This is why automatic hints work for untracked words
even when the selected dictionary only creates a saved definition after a
lookup.

The overlay paints a hint only when it fits at one of the supported font sizes.
It never shortens the text. If no side has room, no automatic hint is shown.

## Rendering and interaction

- Automatic hints are drawn in the same E Ink-compatible text style as manual
  hints and use the page background for contrast.
- A caret points from the visible gloss to the word. It faces down for a
  hint above the word and up for a hint below it.
- **Hint appearance** offers font, size, and a choice of caret or plain text
  under **Definitions on page**.
- **Word Wise → Definitions on page → Hint spacing** adjusts the gap between
  the caret and the word. The default is **Comfortable**. LexiRead also checks
  for clear space between the hint and the neighboring line. If both gaps
  cannot fit, the hint is skipped on that occurrence.
- **Word Wise → Definitions on page → Line spacing for this book** opens up
  the whole book for more hints. It changes KOReader's native per-book setting,
  also available in the reader's bottom menu. Changing it reflows the book.
- The hint's hit area opens the same inline lookup path as a tapped manual
  hint. The display itself does not create a lookup.
- A word with a normal threshold hint uses the manual hint path. The automatic
  path is only used when no manual eligibility exists.
- Known and hidden words are suppressed. A tracked word below the threshold
  may still receive an automatic hint; the threshold governs the mark and card,
  not the automatic eligibility path.
- No network request is made for automatic hints.

## Performance

The first implementation read the whole metadata database into Lua tables on
each overlay refresh. That was both unnecessary and visible on ZenOS: the
600 ms tap-suppression window could close before the probe's hint tap.

The current implementation:

- opens the metadata database once per process;
- prepares indexed headword and form statements;
- resolves only the words actually scanned on the page;
- caches each surface result for the current overlay configuration;
- keeps the track, known, and hidden suppression set in a small table;
- does not rebuild the metadata index on page turns.

The ZenOS tap-suppression probe passes again after the change.

## Files

| File | Responsibility |
| --- | --- |
| `lexiread.koplugin/lexiread/metadata.lua` | Lazy indexed metadata handle and form resolution |
| `lexiread.koplugin/lexiread/hints.lua` | Bundled gloss and 1-5 difficulty lookup |
| `lexiread.koplugin/lexiread/auto_hints.lua` | Level-based eligibility and specialized-term policy |
| `lexiread.koplugin/lexiread/overlay.lua` | Hint-only mark path, per-line density, side fallback |
| `lexiread.koplugin/main.lua` | Configuration, per-surface lookup, bundled fallback |
| `lexiread.koplugin/lexiread/navigation.lua` | Native settings rows and help text |
| `lexiread.koplugin/lexiread-hints.db` | Glosses and difficulty bands |
| `lexiread.koplugin/lexiread-metadata.db` | Label-only Longman metadata and forms |
| `lexiread.koplugin/lexiread/reference-licenses/METADATA-PROVENANCE.md` | Source hash, label scope, redistribution warning |

## Verification

The development test suite and native probes cover:

- an automatic hint paints for an untracked word;
- it paints a caret pointing toward the gloss's word;
- it creates no vocabulary record before tapping;
- tapping records exactly one lookup;
- the stock, ZenOS and SimpleUI profiles all pass the same native probe;
- every one of the 37,349 bundled glosses passes the runtime circularity,
  markup and fragment checks;
- the reported common-word false positives are excluded at Balanced;
- harder words such as `refutation`, `insulate`, and `insulated` are included;
- the level and specialized policies are exercised against the real bundled
  glossary and metadata.

The test harness is part of the development workspace and is not included in
the public source distribution.

## Limitations

- The metadata database is derived from a commercial dictionary's labels. The
  repository ships it with a provenance and rights warning, not a claim that
  the labels are freely redistributable. A distributor must verify the
  applicable rights or remove the file. Without it, automatic hints still use
  the bundled glossary's difficulty for words it contains.
- The policy is a transparent editorial rule set, not a validated difficulty
  model. Real-reader testing may change the level boundaries.
- The label database covers 32,968 headwords and 83,294 forms. It does not cover
  every Longman entry or every phrase, and the label aggregation is deliberately
  conservative.
- Automatic hints are painted only in paginated, single-page EPUB view, matching
  the overlay's existing scope.
- Physical E Ink contrast, ghosting, and touch accuracy have not been tested.
  The verification uses the KOReader emulator, stock KOReader, ZenOS and
  SimpleUI in WSL.
- The metadata and glossary files are packaged as binary data and must not be
  line-ending normalized.
