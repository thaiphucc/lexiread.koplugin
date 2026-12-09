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
| Reader-facing behavior, UI design, UI review, or release readiness | [`lexiread-quality`](skills/lexiread-quality/SKILL.md) |
| Integration with another reader UI (stock KOReader, ZenOS, SimpleUI) or a layout across sizes and color modes | [`lexiread-quality`](skills/lexiread-quality/SKILL.md), including the UI/display matrix |
| KOReader widgets, lifecycle, integration, storage, or emulator setup | `koplugin-skill` under `.agents/skills/` or the host skill catalog |
| Find a capability the current tools lack | `find-skills` |

The repository owns `skills/lexiread-quality/`. Vendored skills and generated
agent links are local. Restore vendored skills from an existing local
`skills-lock.json` with `npx skills install` when needed. Preserve vendored
files and unrelated workspace changes.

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
- `lexiread/compat.lua` detects `stock`, `zenos`, and `simpleui`. ZenOS
  detection covers `ui.zenos`, legacy `ui.zen_ui`, and `PluginLoader`
  loaded/enabled plugin records. SimpleUI integration uses its documented
  `features/sui_quickactions` external action (`lexiread_open`), not private
  window hooks. ZenOS dictionary integration prefers
  `modules/reader/lookup_plugin_items`; the layout wrapper is a fallback only
  when that classifier is unavailable. Host patches are owner-tracked and
  released through `Compat.release(ui)`.
  `tests/host_integration.lua` covers these contracts without requiring a
  host to be installed.
  `tests/native_probe.lua` logs `LEXIREAD NATIVE HOST`; quality logs include
  `detected=<host>`.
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

## Data and licensing

- Exclude raw Longman definitions, examples, audio, images, and entry text from
  releases. Resolve redistribution and provenance before using Longman as a
  local editorial or metadata source.
- Keep W/S frequency, Communication 9000, AWL, register, technical, and subject
  metadata as separate fields.
- Showing an automatic hint leaves lookup counts and review cards unchanged.
  An intentional hint tap counts as one lookup.
