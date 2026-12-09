# LexiRead agent rules

## Scope

These rules apply to the whole repository. LexiRead is a KOReader plugin written in Lua. Optimize for a reader on a small monochrome E Ink screen, not for a web page.

## Required skills

Project skills live in `.agents/skills/`. Restore them with `npx skills install` (see `skills-lock.json`). Local agent links such as `.claude/skills/` are generated on each machine and ignored by git. Do not edit vendored skill files.

Read the relevant `SKILL.md` before starting the work below:

| Work | Required skill |
| --- | --- |
| Find a missing capability or a new specialized workflow | `find-skills` |
| KOReader plugin structure, widgets, lifecycle, menus, storage, emulator checks | `koplugin-skill` |
| Visual direction, layout, hierarchy, interaction design | `frontend-design` and `refactoring-ui` |
| Type scale, line length, line height, serif/sans pairing, emphasis | `web-typography` |
| Labels, buttons, empty states, errors, confirmations, notifications | `ux-writing` |

Use the skills together for UI work. The design skills provide principles; `koplugin-skill` and KOReader source decide what is actually implementable. Do not import web-only assumptions such as CSS frameworks, hover states, animation, or custom fonts into KOReader.

## UI and typography rules

- Use native KOReader widgets and menu navigation. Settings belong in the native LexiRead submenu, not in a separate floating settings popup.
- Design in monochrome first. Establish hierarchy with type, weight, spacing, rules, and alignment; never use color as the only carrier of meaning.
- Use a serif face for sustained reading (definitions, review answers, reading context) and the UI sans face for titles, labels, metadata, and controls.
- Keep body text comfortable: approximately 45–75 characters per line where the widget permits, line height around 1.4–1.6, and a small consistent type scale. Do not use bold, italic, and a larger size on the same phrase unless it is the single primary emphasis.
- Rich text belongs in `TextViewer` with `text_format = "html"`. Use the shared `lexiread/richtext.lua` helpers. Never concatenate unescaped user, dictionary, book, or release-note text into HTML.
- Use real headings, paragraphs, and blockquotes for structure. Do not imitate formatting with repeated spaces or punctuation.
- Preserve the reader's context: Back returns to the originating LexiRead surface; Close ends that surface or session. Do not leave an inert modal underneath another modal.
- Keep touch targets and labels usable at small sizes. Avoid animation and unnecessary E Ink refreshes.
- Every user-facing string goes through `gettext`; use `ngettext` for plurals and `T(...)` for interpolation.

## Verification rules

- Use TDD for behavior changes and commit only after verification.
- Focused suites: `wsl.exe -d LexiRead-Test -u lexiread --cd '/mnt/c/Users/thaih/OneDrive/Documents/ChatGPT/dict' -- bash tests/windows.sh test <suite>`.
- Full suite: the same command without `<suite>`.
- Native checks: `probe stock`, `probe zenos`, `probe simpleui`, `probe stock bundled`, `showcase-empty`, and `showcase-populated` through `tests/windows.sh`.
- Run `python <koplugin-skill>/scripts/validate_plugin.py lexiread.koplugin` after plugin changes when available.
- Report exactly which layers ran. Never claim physical E Ink, touch, ghosting, or device verification unless it was performed.
- Preserve user changes. Do not reset, clean, or overwrite unrelated work.

## Data and licensing

- Do not ship raw Longman definitions, examples, audio, images, or entry text. Longman may be used as a local editorial/metadata source only after the redistribution and provenance question is resolved.
- Keep W/S frequency, Communication 9000, AWL, register, technical, and subject metadata as separate fields. Do not collapse them into one opaque difficulty score.
- Automatic hints must not change lookup accounting or create review cards merely because a word appeared on a page.