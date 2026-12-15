# Word-hint selection experiment

This tooling selects which eligible automatic hints to show from a small
reader-knowledge model. It does not do WSD, does not change displayed
definitions, and keeps every existing rule as a mandatory precondition:
`AutoHints.classify`, Word difficulty, Specialist topics, Known/Hidden, case
hints, missing label rows, layout limits, glossary definitions and review-card
behavior.

## Privacy and licensing boundary

- Captured sentences, annotations, per-word predictions and backups stay under
  `.lexiread-local/word-hint/` (git-ignored). Never commit them.
- The labeler is a reader marking words they do not know from a sentence. Do not
  synthesize labels from lookup history, Known/Hidden, review cards, frequency
  or dictionary entries. Drafts, skips and unseen sentences never become labels.
- A shared preset may contain only code, synthetic fixtures, aggregate reports
  and versioned coefficients with no word, sentence, book passage or reader
  identifier. Review `lexiread.koplugin/lexiread/reference-licenses/WORD-LABELS-PROVENANCE.md`
  before publishing anything derived from the labels database; NC-SA terms and
  the existing DB authorization do not automatically cover new artifacts.

## Local workflow

The seven public-domain Project Gutenberg EPUBs are fetched into
`.lexiread-local/books/` and verified by SHA-256:

```bash
python tools/fetch_test_books.py
python tools/fetch_test_books.py --check
```

Capture sentences, native word positions, scanner boundaries, rendered hints
and unmatched records from isolated KOReader profiles (run from WSL on Windows):

```bash
bash tests/windows.sh capture-hints alice
# ... repeat for sherlock, emma, philosophy, origin, beyond_good_evil, moby_dick
```

Build the locked seeded sample (300 train / 100 validation / 100 test, split by
author, both genres in each split; two 25-sentence training batches first):

```bash
python -m tools.hint_selection.corpus
python -m tools.hint_selection.corpus --verify
```

Start the local annotation page at `http://127.0.0.1:8765/` (binds loopback
only, no external assets):

```bash
python -m tools.hint_selection.annotate
# summary after the first two 25-sentence batches:
python -m tools.hint_selection.annotate --stats --split train --batches train-01 train-02
```

The page shows one sentence at a time, click-to-toggle unknown words, and
supports Confirm, Know all, Skip, Back/edit and keyboard shortcuts. Autosave
writes drafts to SQLite; only a successful confirmation advances the batch.
Skipped sentences replenish from the locked same-book fallback order. Test
annotations stay locked until `evaluate.py --lock-test` records the validation
candidate.

Train and compare policies after confirmed labels exist:

```bash
python -m tools.hint_selection.train
python -m tools.hint_selection.score --profile .lexiread-local/word-hint/profiles/lexiread-hint-profile.json
python -m tools.hint_selection.evaluate --split validation --policy advanced --report .lexiread-local/word-hint/reports/eval-advanced.json
python -m tools.hint_selection.evaluate --split validation --policy logistic_l2 \
    --profile .lexiread-local/word-hint/profiles/lexiread-hint-profile.json
# lock the chosen candidate before annotating/evaluating the test split once:
python -m tools.hint_selection.evaluate --lock-test --split validation \
    --policy logistic_l2 --profile .lexiread-local/word-hint/profiles/lexiread-hint-profile.json
python -m tools.hint_selection.annotate --split test --port 8766
python -m tools.hint_selection.evaluate --split test --policy logistic_l2 \
    --profile .lexiread-local/word-hint/profiles/lexiread-hint-profile.json
```

Install a custom profile by copying the exported JSON to KOReader's settings
directory as `lexiread-hint-profile.json`, then choose **Tools → LexiRead →
Word Wise → Automatic hints → Word selection → Custom profile**. The
experimental preset path is `lexiread-hint-preset.json`; it is not bundled
unless efficacy, privacy and licensing gates pass.

## What is evaluated

- Main criterion on screen: retain at least 70% of positions where `Advanced`
  already hinted correctly, then choose the configuration with the highest
  precision. Report hits/total hints, false positives per 1,000 words, unknown
  words helped/total unknown, miss reasons, per-book counts and paired passage
  bootstrap 95% CI within each book.
- Pre-layout decisions and painted/simulated decisions are reported separately;
  full pages compete for density and geometry, while only confirmed sentence
  labels enter metrics. Missing data is never labelled known.
- A comparison whose baseline has no hits, whose sample is missing, or whose
  precision-difference CI contains zero is **insufficient evidence**, even when
  the point estimate is better.
- `train.py` reads only train labels for parameters/standardization and
  validation labels for threshold/model selection. The test split requires a
  recorded lock and can be opened only once per locked candidate.
- The seven Project Gutenberg classics are a local sanity sample, not a
  representative sample of modern books or readers. Results must not be
  generalized beyond the captured books and the single reader who annotated
  them.

## Verification

```bash
python -m unittest discover -s tests -p 'test_hint_selection*.py' -v
bash tests/quality/run.sh test
bash tests/windows.sh test hint_selection_model
```

Public CI uses synthetic databases and fixtures only. Local captures and reader
labels remain under `.lexiread-local/word-hint/` and are never packaged.
