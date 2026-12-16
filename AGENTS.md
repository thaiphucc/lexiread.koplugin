# LexiRead agent rules

## Scope

These rules apply to the whole repository. LexiRead is a Lua plugin for
KOReader on E Ink readers: monochrome and color devices, 6–10 inches, several
resolutions and orientations, and readers that use stock KOReader, ZenOS, or
SimpleUI.

## Start here

Read only the guidance for the current task.

| Work | Required skill |
| --- | --- |
| Reader-facing behavior, UI design, or UI review | [`lexiread-quality`](skills/lexiread-quality/SKILL.md) |
| Write or update the README, or prepare a release | [`lexiread-quality`](skills/lexiread-quality/SKILL.md), including the [README and release documentation contract](skills/lexiread-quality/SKILL.md#readme-and-release-documentation) |
| Merge an eligible PR or publish a release after its gates pass | [`lexiread-quality`](skills/lexiread-quality/SKILL.md), including [automatic merge and publication](docs/product-quality.md#automatic-merge-and-publication) |
| Integration with another reader UI (stock KOReader, ZenOS, SimpleUI) or a layout across sizes and color modes | [`lexiread-quality`](skills/lexiread-quality/SKILL.md), including the UI/display matrix |
| KOReader widgets, lifecycle, integration, storage, or emulator setup | `koplugin-skill` under `.agents/skills/` or the host skill catalog |
| Find a capability the current tools lack | `find-skills` |
| Plan a medium/large task or clarify an unresolved choice | [Planning and clarification](#planning-and-clarification), then `grill-me` or `grill-with-docs` as directed |

The repository owns `skills/lexiread-quality/`. Vendored skills and generated
agent links are local. Restore vendored skills from an existing local
`skills-lock.json` with `npx skills install` when needed. Preserve vendored
files and unrelated workspace changes.

## Planning and clarification

Inspect the relevant repository code and documentation first. Use tools to
answer factual questions. Read-only discovery does not require an interview.
Grill the remaining decisions before changing files or installing dependencies.

Classify scope by effects, not just file or line counts:

- **Medium/large:** the work changes multiple modules or reader journeys,
  redesigns a structure or contract, affects persisted data or migration,
  changes release behavior, or requires an important trade-off.
- **Small and clear:** the work has a bounded behavior or document surface,
  established conventions, and no user choice that materially changes the
  result.

For every medium or large task, automatically invoke `grill-me`. Do the same at
any size when the goal, constraints, acceptance criteria or priorities remain
unclear after investigation. Ambiguous factual details need more inspection;
user choices need an explicit answer.

Choose `grill-with-docs` instead when the discussion needs durable domain
vocabulary in `GLOSSARY.md`, or an ADR for a hard-to-reverse decision with a
real trade-off. Create those files lazily when there is a genuine entry, not
as placeholders for every task. Otherwise keep the interview in `grill-me`.

Finish clarification before implementation. State the scope, decisions,
acceptance criteria and important exclusions, then obtain the user's explicit
confirmation. Return to grilling if implementation uncovers a new user choice;
do not continue by assuming the answer.

## Preferred skills

Complete the applicable
[planning and clarification](#planning-and-clarification) gate before choosing
a preferred workflow. These are on-demand options, not compulsory reads for
every task. Their selection must preserve all applicable required skills and
the TDD invariant for behavior changes in
[Plugin invariants](#plugin-invariants).

| Skill | Select it when |
| --- | --- |
| `tdd` | Prefer test-first implementation for features, fixes or integration tests. Behavior changes still follow the project's TDD invariant even when the task is otherwise a non-TDD workflow. |
| Available skills from `mattpocock/skills` | Use `ask-matt` to route the task to a fitting skill. Read only the matching skills and their prerequisites, using `setup-matt-pocock-skills` only when a selected workflow needs per-repo issue-tracker or domain-document configuration. Do not load the full catalogue for every task. |
| `improve-codebase-architecture` | Choose architecture deepening or an investigation of concrete module friction. It is already available in the host skill catalog. Do not start an architecture survey merely because a task affects more than one module. |

## Public and private files

| Public: commit | Private: local only |
| --- | --- |
| `AGENTS.md` and the quality harness | API keys, credentials, tokens, signing material |
| Unit, integration, and regression tests | Copyrighted test dictionaries, MDX/MDD sources, and extraction caches |
| Test harness, fixtures, and synthetic test data | Machine-specific configuration, absolute paths, and local profiles |
| CI/CD configuration | `.lexiread-local/`, `dist/`, local release evidence, `skills-lock.json`, vendored skills |

A test may use private assets only through a documented local path. Keep the
asset out of Git, fail or skip explicitly when it is missing, and record the
coverage gap. Never present a skipped private-data check as a pass.

## Workspace and runtime cleanup

After a task, remove temporary files and caches it created, and keep local
evidence only while it is still needed.

- The WSL test root `/home/lexiread/lexiread-test` keeps only `install/`,
  `tools/`, and `python-deps/`. Delete retained `profiles/`, scratch `work/`,
  old probe output, and caches when done. `LEXIREAD_KEEP_PROFILE=1` is only for
  active debugging; remove the retained profile before handoff.
- Delete stale `.lexiread-local/` screenshots, temporary packages, and probe
  caches. Preserve user data, annotations, reports, and release evidence the
  task still references.
- When deleting files inside the WSL test distro, reclaim VHDX space if the
  file is materially larger than `df` usage, using a clean export/import or
  supported compaction. Verify the runtime still starts, then delete any
  temporary export.

## Automatic delivery and verification reuse

- For authorized project changes, commit only the completed task's own files,
  then merge and release automatically when every applicable gate passes.
  Follow [automatic merge and publication](docs/product-quality.md#automatic-merge-and-publication);
  an explicit user instruction to defer or stop takes precedence.
- For review or test requests, run a fresh check if explicitly requested.
  Otherwise reuse the immediately preceding passing evidence when it covers the
  requested behavior and still identifies the same candidate, test inputs,
  environment and relevant dependencies. Report what was reused.
  If evidence is missing or mismatched, run the smallest applicable check, or
  add a discriminating test for an uncovered risk when edits are authorized.
  For review-only work, report coverage gaps without editing. Do not create
  duplicate tests merely to avoid a rerun.
- Re-run affected checks after a relevant change. Failed, skipped, missing,
  stale, or inconclusive evidence never satisfies a gate. Preserve independent
  review and all applicable native, packaging, and release requirements.

## Plugin invariants

- Keep settings in KOReader’s native LexiRead submenu. Back restores the
  originating surface. Close ends the surface or session.
- Use `TextViewer` with `text_format = "html"` and the
  [shared rich-text helpers](lexiread.koplugin/lexiread/richtext.lua). Escape
  user, dictionary, book, and release-note text before inserting it into HTML.
- Localize user-facing strings with `gettext`, using `ngettext` for plurals and
  `T(...)` for interpolation.
- Use TDD for behavior changes and verify before committing. Report the checks
  that ran and the limits of the evidence.

## UI integration contract

Treat stock KOReader, ZenOS, and SimpleUI as independent, optional UI plugins.
LexiRead must not require one of them, replace its navigation, or break its
normal reading, dictionary, paging, or gesture behavior.

- Detect host capabilities at runtime. Use documented plugin seams and native
  APIs; prefer `ui.zenos`, `ui.menu`, `UIManager`, `Menu`, `TouchMenu`, and
  `pcall(require, ...)` over assumptions about a host version or menu tree.
- Do not hard-code a host’s menu path, private functions, or internal state.
  When a supported seam exists, use it; otherwise keep the stock fallback and
  keep LexiRead actions reachable.
- Isolate every host patch by owner. Install once, make it idempotent, restore
  or release it on close, and avoid duplicate buttons or leaked wrappers.
- Keep host integration out of the overlay paint path and away from page-turn
  hot paths. Never change a host setting globally to make LexiRead visible.
- Verify repeated open/close, Back, page turns, dictionary lookup, and restart
  behavior. The shared LexiRead database and settings must work identically
  across hosts.
- A host may be absent from a test run. Record it as untested; do not claim
  compatibility from code inspection.

## Display contract

- Support monochrome and color, 6–10 inch screens, portrait and landscape, and
  day/night modes. Do not encode meaning by color alone.
- Use native scaling and dimensions (`Screen:scaleBySize`, `Screen:getWidth()`,
  `Screen:getHeight()`) and native widgets. Do not hard-code device pixels,
  panel widths, font heights, or a single aspect ratio.
- Derive ink and background from KOReader theme values. Check grayscale,
  night mode, text wrapping, clipping, pagination, touch targets, and D-pad or
  hardware-key behavior where available.
- Keep text and controls stable across refreshes. Avoid decorative color,
  animation, and unnecessary redraws, especially on E Ink.

## UI and display verification matrix

For any UI integration or rendering change, exercise at least:

| Host | Display | Size class |
| --- | --- | --- |
| stock KOReader | monochrome | 6–7 inch |
| stock KOReader | color | 7–8 inch |
| ZenOS | monochrome and color | 6–8 inch |
| SimpleUI | monochrome and color | 6–8 inch |
| One host | monochrome and color | 10 inch |

Exercise portrait and landscape when layout depends on width, and day and night
when ink or contrast changes. Use the project quality runner for the display
matrix and the host-specific native probes for menu and dictionary integration.
Capture every changed surface at the smallest and largest sizes. Inspect the
actual PNGs at rendered size.

Record only configurations actually run: host and version, color mode,
resolution, orientation, theme, entry path, assertions, and screenshots. An
untested host, size, orientation, or device is a coverage gap, not a pass.

## Target-device performance

For performance-sensitive work, attempt a target CPU/ISA emulation benchmark
for Kindle Paperwhite 5 and a specified Kobo model when a suitable environment
is available. Use representative KOReader workloads and record the device
model, CPU/ISA, runtime, emulator, host, workload, and measurement method.
Report an unavailable or unvalidated emulator as a coverage gap. Label
emulated timings separately; do not assume they match physical-device latency,
memory, rendering, or power use. Physical-device results remain the evidence
for performance on that hardware.

## Customization contract

LexiRead is a reading aid, not a fixed curriculum. Users must be able to tune
the behavior that affects their reading. Treat configurability as a default
requirement for new user-facing behavior, not an afterthought.

- Put every new user-facing policy behind a native setting with a default that
  preserves existing behavior. Keep settings in the native LexiRead submenu,
  not a separate settings dialog.
- Never hard-code a learning policy that a reader would reasonably want to
  change: daily volume, ordering, answer content, interval policy, hint
  difficulty, specialized-term inclusion, and help visibility all belong in
  settings.
- Store the option **index** for choice lists and resolve it through a single
  settings function (`Navigation.option(key, index).value`). Do not mix indexes
  and values in callbacks, menu state, or runtime code. Test the callback path
  from menu selection to resolved setting.
- Prefer one understandable category over several heuristic toggles. Labels
  must describe what the reader will see, not internal model terms. If a
  setting needs a long explanation, add long-press help and revise the label.
- Keep defaults backward compatible. Migrate old settings in memory when their
  meaning changes; do not silently rewrite stored user choices.
- Make long-press help available for new surfaces. Use the native `help_text`
  path on `TouchMenu`; use `lexiread/help.lua` for classic `Menu` screens and
  preserve any existing hold action as an explicit button.
- Keep settings free of side effects until the user changes them. When a
  setting changes, refresh only the affected surface.

## Data and licensing

- Exclude raw Longman definitions, examples, audio, images, and entry text from
  releases. Resolve redistribution and provenance before using Longman as a
  local editorial or metadata source.
- Keep W/S frequency, Communication 9000, AWL, register, technical, and subject
  metadata as separate fields.
- Showing an automatic hint leaves lookup counts and review cards unchanged.
  An intentional hint tap counts as one lookup.
