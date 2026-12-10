# LexiRead product quality

Start with an observable reader outcome. State the entry point, action, and expected result. Add the original failure and an adjacent state that could regress. Use the smallest profile and fixture that reproduce the defect, then exercise the changed path with realistic content.

## Verification layers

| Layer | What it establishes |
| --- | --- |
| Deterministic tests | Content extraction, ordering, pagination, accounting, persistence, navigation callbacks, and expected error handling for known inputs. |
| Native KOReader probe or walkthrough | The real widgets launch, render, and receive interactions. Record the path and any assertions the probe makes. |
| Screenshot review | Legibility, clipping, alignment, hierarchy, and which control appears actionable. Inspect the actual captures at their rendered size. |
| Physical device | Ghosting, refresh behavior, touch and hardware-key ergonomics, and performance on the tested hardware. |

### Portable checks

From the repository root on Linux or WSL:

```bash
bash tests/quality/run.sh test
python3 tools/fetch_test_books.py
bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub .lexiread-local/ux/lookups-small 430 620
bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub .lexiread-local/ux/lookups-wide 600 800

# Host, color and orientation examples.
LEXIREAD_QUALITY_HOST=zenos LEXIREAD_QUALITY_COLOR=1 \
    bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/lookups-zenos-color 800 600
LEXIREAD_QUALITY_HOST=simpleui LEXIREAD_QUALITY_NIGHT=1 \
    bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
    .lexiread-local/ux/lookups-simpleui-night 758 1024
```

The deterministic test can use an installed Lua interpreter. The native probe expects a test book with the scripted lookup targets and requires a KOReader Linux runtime and graphical display. Its default runtime is `~/lexiread-test/install/lib/koreader`. Supply the runtime directory as the last argument when it lives elsewhere. The commands above use a pinned public-domain EPUB. Keep book text and reader data out of tracked artifacts unless cleared for use. Link the generated artifacts and review the relevant frames.

Run the KOReader skill’s `validate_plugin.py lexiread.koplugin` after plugin changes when available. Report which checks its local toolchain could execute.

### Packaged candidate and night mode

Use `LEXIREAD_QUALITY_PACKAGE` to smoke-test the installable artifact rather
than copying the working tree. The path may point at any release candidate or
locally built ZIP:

```bash
LEXIREAD_QUALITY_PACKAGE=.lexiread-local/quality-draft/v0.7.2/lexiread.koplugin.zip \
  bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
  .lexiread-local/quality-draft/package-smoke 430 620
```

Set `LEXIREAD_QUALITY_NIGHT=1` with `lookups` to exercise the same flow in night
mode. The probe toggles KOReader night mode before loading the lookup fixtures
and fails if the device does not report `night_mode`. Set
`LEXIREAD_QUALITY_COLOR=1` for a color-rendering profile; the default is
monochrome-safe rendering. Portrait and landscape are selected by the width and
height arguments. Keep each mode and orientation as a separate run:

```bash
LEXIREAD_QUALITY_NIGHT=1 LEXIREAD_QUALITY_COLOR=1 \
LEXIREAD_QUALITY_PACKAGE=/path/to/lexiread.koplugin.zip \
  bash tests/quality/run.sh lookups .lexiread-local/books/alice.epub \
  .lexiread-local/quality-draft/night-color-landscape 800 600
```

The variables can be combined. Record the package checksum, viewport,
orientation, color mode, theme, log and screenshots for each run. The probe
exits nonzero on a failed assertion; a timeout or reader error prints the tail
of `probe.log`.

### Existing Windows test host

On the configured host, run `wsl.exe -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh test <suite>` from the repository in PowerShell. Omit `<suite>` to run the full local suite. The existing local Windows runner additionally supports `probe stock`, `probe zenos`, `probe simpleui`, `probe stock bundled`, `showcase-empty`, and `showcase-populated`. Run a stock probe before the populated showcase to seed its profile. These commands require local test assets and configured profiles. Use the portable checks available in a fresh checkout and record any gaps in the host-specific matrix.

### Native evaluation

Walk the changed flow through its normal entry point in a disposable profile. Start from the reader’s task and explore at least one adjacent interaction that could expose a regression. Use realistic data alongside empty, missing, short, and long content when those states affect the flow. For lookup context, include a short sentence, a long sentence whose match is near the end, and a missing or unresolvable occurrence. For a list, cover a single page and a populated list that needs paging. Exercise first and last page controls, back from a detail, and dismissal with Close. Check that the originating surface is usable immediately after Back.

Use a narrow viewport and a second size for layout changes. Exercise stock KOReader first, then the relevant ZenOS or SimpleUI configuration when the change touches shared menus, widgets, or compatibility. Include large text, a long localized label, or dark mode when the change affects them. State the versions, sizes, and input methods actually exercised. Keep physical-device findings distinct from emulator observations.

### Display and host matrix

UI integration changes cover the following minimum matrix. A host can be
stock KOReader, ZenOS, or SimpleUI; each is optional at runtime and may be the
only UI plugin installed.

| Host | Display | Size class | Required cases |
| --- | --- | --- | --- |
| stock KOReader | monochrome | 6–7 inch | portrait and landscape, day mode |
| stock KOReader | color | 7–8 inch | portrait and landscape, day and night |
| ZenOS | monochrome | 6–8 inch | portrait and landscape, day mode |
| ZenOS | color | 6–8 inch | portrait and landscape, day and night |
| SimpleUI | monochrome | 6–8 inch | portrait and landscape, day mode |
| SimpleUI | color | 6–8 inch | portrait and landscape, day and night |
| one host | monochrome and color | 10 inch | portrait and landscape, day and night |

Use the closest available emulated viewport and record the actual pixel
dimensions and the nominal size class; do not claim a physical screen size
from an emulator. For each changed surface, capture the smallest and largest
size in scope. Verify that color is never the only carrier of meaning and that
night mode keeps text, rules, icons, and page content legible.

The host probes cover dictionary buttons, native menus, Back, paging, and
lookup/hint taps. The quality probe covers the lookup list and profile at
multiple viewports. Run them with local assets under `.lexiread-local/`; those
assets and any copyrighted dictionaries stay private. Public CI runs only
portable tests and packaging. Record any host or size class that was not run as
**untested**.

For a significant journey or release-critical change, use one independent evaluator when possible. The implementer supplies the candidate, acceptance criteria, steps to reach the surface, fixtures, and capture paths. A read-only evaluator with fresh context or a human reviewer should exercise the candidate and inspect the renders, starting from the criteria rather than the implementer’s verdict. If only the implementer can review, record that and which evidence is still missing. [Anthropic’s generator–evaluator workflow](https://www.anthropic.com/research/harness-design-long-running-apps)

For each criterion in scope, record **pass**, **finding**, or **untested** with its evidence or the reason it could not be exercised. A screenshot can establish which content was visible at capture time. Exercise the controls to establish that navigation and actions work.

For each finding, record the build and configuration, steps, expected and observed behavior, and evidence. Mark as **blocking** a crash, data loss, broken core action or return path, illegible required information, or unreachable essential control in a supported configuration. Record other issues with the user impact. Fix applicable findings and retest the original and adjacent flows. Close a finding with the passing observation or record the accepted deferral and reason. When a defect recurs, put the lesson where it changes future work. Use a repository rule for an invariant, a shared component for repeated UI behavior, a deterministic test for a reproducible failure, or a QA criterion for a visual or interaction judgment. [OpenAI’s repository-local harness guidance](https://openai.com/index/harness-engineering/)

## Release gate

Verify and record the build proposed for release. The automated [Check and package workflow](../.github/workflows/check.yml) runs portable regressions, builds the installable ZIP, checks its required files and databases, and validates harness syntax. Both the required check and the tag job compare the source, updater-required, and ZIP runtime Lua file sets, and exercise the current updater against a ZIP missing `compat.lua`. Both jobs also validate their candidate ZIP against the pinned published v0.7.3 and v0.7.4 updaters. Keep these checks for direct upgrades, and update the published-updater pins as supported releases change. An installed updater's required list is a compatibility floor; it cannot identify files introduced by a future release. The tag job verifies the release version, generates and checks the ZIP checksum, and creates a draft. Smoke-test the installable ZIP in a clean profile when packaging or initialization changed. A `LEXIREAD QUALITY SKIP` result (exit 3) is a coverage gap, never a pass.

### Automatic merge and publication

The repository owner authorizes agents to commit authorized project changes and merge eligible PRs automatically, then prepare and publish a release when every applicable gate passes. No additional owner approval is required for an individual commit, merge, or publication. An explicit instruction to defer or stop takes precedence. This authorization does not waive a failed, missing, skipped, inconclusive, or outdated gate; keep the candidate unmerged or the release unpublished until the missing evidence is obtained.

Use this authority only for same-repository PRs whose changes and checks are authorized for the current task. External PRs and forks remain subject to explicit review. Keep `master` protected with an up-to-date `verify` status check. Enable repository auto-merge for this controlled path, with no required human review or administrator bypass.

#### Candidate identity

- Use the current target branch and a PR head that contains it. If the PR gains commits after evidence was collected, rebind only evidence whose relevant inputs remain demonstrably identical; retain its original provenance and obtain the required current-head `verify` status.
- Bind every local native, UI and screenshot result to a source SHA and a package SHA-256. A merge request without a matching head and current checks is incomplete evidence.
- Bind the release tag to the exact merged commit. The tag must resolve to that commit in the final `master`, not to a pre-merge checkout or another branch.
- Publish only after the tag workflow's `headSha` matches that commit and its `verify` and `release` jobs succeed.

#### Required evidence before merge

Run the applicable unit, UI-model, native, packaging, initialization and display checks for the change. Include independent review for changed critical journeys or release-critical paths. Check the README against the intended candidate using the [README and release documentation contract](../skills/lexiread-quality/SKILL.md#readme-and-release-documentation). Resolve blocking behavior and legibility findings on the same candidate.

The portable GitHub job is only one input to this gate. A missing asset, skipped required check, unavailable independent evaluator, unknown result or newly changed candidate blocks progress. Untested configurations outside the affected scope remain coverage gaps, not evidence that they work.

For a review or test request, reuse the immediately preceding passing check when its evidence covers the requested behavior and still matches the candidate content, test inputs, environment, and relevant dependencies. Report the reused command, result, and candidate identity. Run the smallest applicable check when the evidence does not match; add a new discriminating test only for a real coverage gap, not to duplicate the previous test. An explicit request for a fresh run is not reusable evidence. Independent review remains independent and must cover the final candidate's relevant changes.

Record deferred findings without hiding their impact. Keep one evidence record per candidate with the draft release or in the private working handoff until there is a draft. Update the record and rerun affected checks if the candidate changes. Reuse evidence across different commit IDs only when the relevant source, package, test inputs, environment, and dependencies are demonstrably identical; record how identity was established.

| Evidence | Record |
| --- | --- |
| Candidate | Target branch, PR head, merged commit, tag, ZIP checksum |
| Deterministic and package checks | Exact SHAs, commands, outcomes, log paths, and any skipped checks |
| README | Candidate version, release channel, KOReader target, tag-specific install links when applicable, and verification of public feature claims |
| Native and screenshot review | Exact candidate/package SHAs, KOReader version, configuration, entry points, outcomes, capture paths, and reviewer |
| Findings | Severity, disposition, and passing retest evidence or accepted deferral |
| Coverage gaps | Untested profiles, states, input methods, or physical devices |
| Outcome | Merge SHA, tag run, published release URL, or the exact blocked gate and project state left intact |

#### Merge and publish

1. Confirm the PR head, target branch and applicable evidence still match. Request normal protected merge with `gh pr merge --auto --match-head-commit <sha>`. Do not use `--admin`, direct pushes or auto-merge for an untrusted or unverified PR.
2. Wait until the PR is actually merged. Obtain the merged commit from `origin/master`; do not infer it from the local PR branch.
3. Create a new tag from that exact merged commit. A `vX.Y.Z` tag is stable; a `vX.Y.Z-<suffix>` tag is a prerelease. Both must match the base version in `_meta.lua`. Do not move an existing tag.
4. Let the tag job create a **draft only** through [the release-channel helper](../tools/release_channel.py). `v*` tags never publish themselves after this portable subset passes.
5. Confirm the tag job succeeded at the exact merged SHA. Check the ZIP checksum and the draft's tag, target and channel. For applicable native or UI-critical checks, use the final candidate's package artifacts rather than a stale working-tree claim.
6. If every applicable gate is green, publish that existing draft with `gh release edit <tag> --draft=false`. Preserve the tag-derived channel: stable releases become latest; suffixed releases stay prerelease and are not marked latest. The in-app updater continues to ignore drafts and prereleases.
7. Record the observed result and evidence in the format above. A failed or indeterminate step leaves the PR, merged commit, tag or draft intact and reports its exact state. Retry side-effecting commands only after checking their actual remote result; never overwrite a release or force-push a tag.
