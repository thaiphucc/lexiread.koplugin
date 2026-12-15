# LexiRead tests

These tests are part of the public source tree. Private books, dictionaries,
credentials, emulator profiles, screenshots, and local output paths stay out of
Git. The default local workspace is `.lexiread-local/`, which is ignored.

## Public suites

Run with the project’s Lua runtime or KOReader’s bundled LuaJIT:

```bash
# Portable quality tests. No reader runtime or private assets required.
bash tests/quality/run.sh test [koreader-runtime]

# CI runs the baseline as required, and reports the anchored feature test as a
# coverage-gap warning when this branch does not export its API yet.
lua5.1 tests/quality/context.lua "$PWD"
lua5.1 tests/quality/context_anchored.lua "$PWD" || test $? -eq 3

# Full unit and UI-model suite in a configured KOReader runtime.
lua tests/run.lua "$PWD"
```

On the Windows WSL test host:

```powershell
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh test
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh test tracker
```

`tests/run.lua` runs every Lua unit/UI-model suite. `tests/windows.sh` adds
native probes, real-book checks, dictionary matrices, screenshot capture, and
isolated hint-selection sentence capture:

```bash
bash tests/windows.sh capture-hints alice
```

The hint-selection capture writes under `.lexiread-local/word-hint/captures/`
and never enters Git or the plugin ZIP. See
[`tools/hint_selection/README.md`](../tools/hint_selection/README.md) for the
local annotation, training, scoring, evaluation and profile workflow.
Those commands require a local KOReader runtime and the assets described below.

## Native and display checks

```bash
# Stock, ZenOS, SimpleUI native probe.
bash tests/windows.sh probe stock
bash tests/windows.sh probe zenos
bash tests/windows.sh probe simpleui

# Portable lookup UI probe on a real EPUB.
bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/lookups 430 620

# ZenOS, color, landscape; the companion archive lives in .lexiread-local.
LEXIREAD_QUALITY_HOST=zenos LEXIREAD_QUALITY_COLOR=1 \
    bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/lookups-zenos-color 800 600

# Smoke-test a package ZIP rather than the working tree.
LEXIREAD_QUALITY_PACKAGE=/path/to/lexiread.koplugin.zip \
    bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/package-smoke 600 800

# Night-mode color run in landscape.
LEXIREAD_QUALITY_NIGHT=1 LEXIREAD_QUALITY_COLOR=1 \
    bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/night-color-landscape 800 600
```

The quality probe emits `LEXIREAD QUALITY SKIP` when the checked-out plugin
version does not have the required feature and exits 3. That is a coverage
gap, not a pass. The portable runner also exits 3 when anchored-context
coverage is unavailable. Run the probe on the branch or tag that contains the
feature.

## Private assets

The following are intentionally ignored and must be supplied per machine:

- `.lexiread-local/`: KOReader runtime profiles, test books, generated
  fixtures, screenshots, downloaded dictionaries, and release evidence.
- Copyrighted or otherwise restricted test dictionaries, including any MDX/MDD
  source and extraction caches.
- API keys, credentials, signing material, and host-specific absolute paths.

Do not add those assets to a commit. Keep test references relative to the
repository where possible, and fail or skip explicitly when an asset is absent.
Document the resulting coverage gap.

## CI

`.github/workflows/check.yml` runs the portable regression and builds/checks the
installable ZIP. It does not require private books, dictionaries, credentials,
or emulator profiles. Tag jobs create a draft release only. Publication is a
separate agent action after the applicable evidence and exact merged-candidate
checks in the [release gate](../docs/product-quality.md#automatic-merge-and-publication).
