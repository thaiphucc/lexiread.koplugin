# Automatic Word Wise hints

LexiRead can show a short gloss after repeated lookups, when the reader asks
for a hint, or automatically based on the word's metadata.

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
| `auto_hint_density` | Balanced | **Word difficulty** offers Rare academic words, Balanced, or Broader support |
| `auto_hint_technical` | off | Allow entries with a technical label |
| `auto_hint_subject` | off | Allow entries with subject labels such as LAW or MEDICINE |
| `auto_hint_awl` | on | Promote W3/S3 academic-word-list candidates within the selected difficulty |

The controls are disabled when Word Wise is off, the definition source is
empty, or the metadata database is missing. They do not open a separate
floating settings dialog; they follow the native KOReader reader menu's Word Wise
submenu.

## Metadata source

`lexiread.koplugin/lexiread-metadata.db` is a label-only index built from a
local user-supplied **LDOCE6** MDX file. It contains no definitions, examples,
audio, images, or entry text.

- 32,968 headwords.
- 83,294 surface forms, including generated inflections.
- Source SHA-256: `c26037aee236dcc23043d42f893b606a8eecf5dd20725c6ebdf4c7f2b9f1d740`.
- Build tool: `tools/build_longman_metadata.py`.
- Provenance and redistribution warning: `lexiread.koplugin/lexiread/reference-licenses/METADATA-PROVENANCE.md`.

The following labels are retained per headword:

| Label | Use |
| --- | --- |
| W1/W2/W3 | Written-frequency bands |
| S1/S2/S3 | Spoken-frequency bands |
| Communication 9000 | Longman's three reading bands, separate from W/S |
| AWL | Academic Word List membership |
| `registerlab` | Formal/informal style, technical, subject, and other labels |
| POS and source keys | Provenance and form generation |

The metadata is not a difficulty score. A word can be common in writing but
rare in speech, academic without being rare, or technical without having a W/S
label.

## Selection policy

The policy is implemented in `lexiread/auto_hints.lua` and is deliberately
rule-based rather than a single weighted score.

1. Exclude words with W1 or W2, or with S1 or S2. These are already common in
   the reading context the feature serves.
2. Exclude Communication 9000 band 3 (the high-frequency band).
3. Exclude words whose entry consists entirely of domain-specific senses
   unless the matching technical or subject switch is enabled. If an entry has
   both flags, both switches must be enabled.
4. Assign a tier from the remaining labels.
   - Tier 1 is W3 or S3 with AWL promotion.
   - Tier 2 adds other W3/S3 words and words without W/S in Communication band 1 with at least seven characters.
   - Tier 3 adds words without W/S in Communication band 2 with at least seven characters.
5. **Rare academic words** uses tier 1. **Balanced** includes tiers 1 and 2.
   **Broader support** includes all three tiers. Without a frequency or
   Communication label, a word can get a hint through lookups or a manual
   request. Difficulty is independent of the number of hints on a page.
6. Rank within the page by tier, then lower written/spoken frequency, lower
   Communication band, AWL membership, and finally the formal/informal style
   flag. This is a deterministic order, not a learned model.
7. Allow at most one automatic hint on a line. Automatic hints may use the
   other side of the word when the configured side is occupied by the adjacent
   line. Manual hints keep the configured side.

Examples from the bundled database:

| Word | Relevant labels | Result |
| --- | --- | --- |
| argument | W1, S1, Communication 3 | excluded |
| analysis | W3, S3, Communication 2, AWL | tier 1 at every difficulty |
| abandon | W3, Communication 2, AWL | tier 1 |
| ubiquitous | Communication 1, no W/S, length 10 | tier 2 |
| conundrum | no W/S, no Communication | qualifies by repeated lookup or explicit request |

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
| `lexiread.koplugin/lexiread/auto_hints.lua` | Rule-based eligibility and density tiers |
| `lexiread.koplugin/lexiread/overlay.lua` | Hint-only mark path, per-line density, side fallback |
| `lexiread.koplugin/main.lua` | Configuration, per-surface lookup, bundled fallback |
| `lexiread.koplugin/lexiread/navigation.lua` | Native settings rows and help text |
| `lexiread.koplugin/lexiread-metadata.db` | Label-only Longman metadata |
| `lexiread.koplugin/lexiread/reference-licenses/METADATA-PROVENANCE.md` | Source hash, label scope, redistribution warning |

## Verification

The development test suite and native probes cover:

- an automatic hint paints for an untracked word;
- it paints a caret pointing toward the gloss's word;
- it creates no vocabulary record before tapping;
- tapping records exactly one lookup;
- the stock, ZenOS and SimpleUI profiles all pass the same native probe;
- every one of the 37,349 bundled glosses passes the runtime circularity,
  markup and fragment checks.

The test harness is part of the development workspace and is not included in
the public source distribution.

## Limitations

- The metadata database is derived from a commercial dictionary's labels. The
  repository ships it with a provenance and rights warning, not a claim that
  the labels are freely redistributable. A distributor must verify the
  applicable rights or remove the file. Without it, automatic hints stay off
  and the rest of LexiRead continues to work.
- The policy is a transparent editorial rule set, not a validated difficulty
  model. Real-reader testing may change the tier boundaries or density.
- The label database covers 32,968 headwords and 83,294 forms. It does not cover
  every Longman entry or every phrase, and the label aggregation is deliberately
  conservative.
- Automatic hints are painted only in paginated, single-page EPUB view, matching
  the overlay's existing scope.
- Physical E Ink contrast, ghosting, and touch accuracy have not been tested.
  The verification uses the KOReader emulator, stock KOReader, ZenOS and
  SimpleUI in WSL.
- The metadata file is packaged as binary data and must not be line-ending
  normalized.
