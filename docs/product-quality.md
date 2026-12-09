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
Host integration uses runtime capability detection: `ui.zenos`, legacy
`ui.zen_ui`, `ui.simpleui`, and `PluginLoader` loaded/enabled records. The
deterministic `host_integration` suite covers missing hosts, legacy ZenOS
aliases, SimpleUI Quick Action owner handoff/unregister, ZenOS classifier
fallback and patch restoration. The native probes log `LEXIREAD NATIVE HOST`
and assert the SimpleUI `lexiread_open` registration; quality runs log both
the requested and detected host.

The 2026-12-09 post-integration matrix passed 13 cases: stock monochrome
430×620, stock color 600×800, stock color night 800×600, stock monochrome
1200×1600, stock color night 1600×1200; ZenOS 4.4.1 monochrome portrait and
landscape, color portrait, and color night landscape; SimpleUI 3.1.1
monochrome portrait and landscape, color portrait, and color night landscape.
Evidence is in `.lexiread-local/quality-draft/ui-matrix-v1.md`. The native
probes for all three hosts passed. This is emulator evidence, not physical
E Ink verification.

For a significant journey or release-critical change, use one independent evaluator when possible. The implementer supplies the candidate, acceptance criteria, steps to reach the surface, fixtures, and capture paths. A read-only evaluator with fresh context or a human reviewer should exercise the candidate and inspect the renders, starting from the criteria rather than the implementer’s verdict. If only the implementer can review, record that and which evidence is still missing. [Anthropic’s generator–evaluator workflow](https://www.anthropic.com/research/harness-design-long-running-apps)

For each criterion in scope, record **pass**, **finding**, or **untested** with its evidence or the reason it could not be exercised. A screenshot can establish which content was visible at capture time. Exercise the controls to establish that navigation and actions work.

For each finding, record the build and configuration, steps, expected and observed behavior, and evidence. Mark as **blocking** a crash, data loss, broken core action or return path, illegible required information, or unreachable essential control in a supported configuration. Record other issues with the user impact. Fix applicable findings and retest the original and adjacent flows. Close a finding with the passing observation or record the accepted deferral and reason. When a defect recurs, put the lesson where it changes future work. Use a repository rule for an invariant, a shared component for repeated UI behavior, a deterministic test for a reproducible failure, or a QA criterion for a visual or interaction judgment. [OpenAI’s repository-local harness guidance](https://openai.com/index/harness-engineering/)

## Release gate

Verify and record the build proposed for release. The automated [Check and package workflow](../.github/workflows/check.yml) runs the context regression, builds the installable ZIP, and verifies its contents. Its tag job verifies the release version, generates and checks the ZIP checksum, and creates a draft. Smoke-test the installable ZIP in a clean profile when packaging or initialization changed. Keep publication subject to explicit authorization.

Before publication, require passing applicable deterministic and package checks, observed native results for changed critical journeys, and completed screenshot review for changed layouts. Resolve blocking behavior and legibility findings and retest them on the candidate. Record deferred findings, any untested configurations, and any physical-device limits. Missing required evidence keeps the candidate in draft. Use independent review when the scope warrants it and record who evaluated the build.

Keep one evidence record per candidate with the draft release or in the working handoff until there is a draft. Update the record and rerun affected checks if the candidate changes.

| Evidence | Record |
| --- | --- |
| Candidate | Commit, tag or version, ZIP checksum |
| Deterministic and package checks | Commands, outcomes, log paths, and any skipped checks |
| Native and screenshot review | KOReader version, configuration, dimensions, entry points, outcomes, capture paths, and reviewer |
| Findings | Severity, disposition, and passing retest evidence or accepted deferral |
| Coverage gaps | Untested profiles, states, input methods, or physical devices |
| Decision | Draft status, outstanding blockers, and explicit publication authorization when granted |
