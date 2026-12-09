# LexiRead product design

LexiRead helps readers understand the current passage and remember words they chose to look up. Keep the book readable during a lookup, make the next action obvious, and return the reader to the place and surface they came from. Verify native widget behavior against the KOReader version in scope. [KOReader Development Guide](https://github.com/koreader/koreader/blob/master/doc/Development_guide.md)

## Typography and layout

| Role | Treatment |
| --- | --- |
| Word or screen title | Native sans-serif title role. Give it enough room to wrap or use the native shrink-to-fit behavior where needed. |
| Definition, review answer, reading context | Serif body text, preferably about 45–75 characters per line and 1.4–1.6 line height where the widget and display permit. Keep text legible at the reader’s font setting. |
| Section heading | Bold sans-serif. Place it closer to the content it names than to the preceding section. |
| Source, date, count, status | Quiet sans-serif metadata with sufficient contrast. Keep it visibly related to the specific entry it describes. |
| Control | Native sans-serif widget with a readable label and a comfortable hit area. Preserve keyboard or D-pad navigation where the target supports it. |

- Build a small type hierarchy using KOReader’s existing roles. Change one emphasis at a time. Use real heading, paragraph, and blockquote structure in [the shared rich-text helper](../lexiread.koplugin/lexiread/richtext.lua).
- Use the native widgets’ spacing and scaling. Keep a consistent inset, align neighboring rows, and use a larger gap between groups than within them. Add a rule when it clarifies the boundary. Check long headings, translated labels, and large text at the narrowest supported viewport in scope.
- Keep related text and actions together when paging. Show pagination controls when there is another page. Verify that the last row and page controls remain visible and actionable at small sizes. Reuse [list chrome](../lexiread.koplugin/lexiread/listchrome.lua) and [list headers](../lexiread.koplugin/lexiread/listheader.lua) when the patterns fit.
- Use the same unambiguous date and time for a lookup in the list, passage options, and profile. Keep the date beside the entry and use the full row width for prose.
- Show the complete sentence containing the actual selected occurrence when the source and space allow it. For a fixed-size preview, keep the selected word visible, keep whole words, and mark both clipped edges. Use [the shared context helper](../lexiread.koplugin/lexiread/context.lua) and the renderer’s actual fit check. Scrollable details keep the saved text or full sentence. Use an empty-state label for missing excerpts; show likely fragments without inventing missing text.
- Read the layout in grayscale. Use text, ink weight, spacing, and position to communicate state. Keep secondary details readable and make touch targets distinguishable from section headers or read-only rows.

## Reader journeys

| Surface | What the reader should be able to do |
| --- | --- |
| Reading page and Word Wise | Read the passage with the aid in the available line space. Associate the complete hint with its word and intentionally tap either without interfering with page turns. Omit a hint if it cannot fit. |
| Dictionary popup and word profile | Read the lookup, see the word’s status, and open its profile or history. Dismiss the popup when replacing it with another modal surface. |
| Lookup history | Identify the occurrence in its book and read a concise excerpt containing the looked-up word, including when the match is late in a long sentence. Keep source and chapter metadata visually separate from the passage. An unavailable excerpt leaves the entry and any valid action usable. |
| My words and This book’s lookups | Recognize scope from the title, scan or page through entries, and open the appropriate detail. Keep reports read-only except for clearly actionable rows. Preserve the relevant filter and page when returning. |
| Review | Identify the due word, read its answer and context, choose a grade with a visible interval, and undo an accidental grade. Closing the answer must leave the schedule unchanged. |
| LexiRead submenu | Find reading and review actions first, read status in the submenu, and find settings under their relevant native menu group. |
### Host entry points

LexiRead keeps one native `addToMainMenu` submenu on every host. Host
integration adds or preserves entry points without replacing the host's
navigation:

- Stock KOReader: the native LexiRead submenu is the entry point.
- ZenOS: `showLexiReadMenu` uses the App Launcher resolver before walking the
  stock menu tree, because Zen Mode can remove the Tools tab. Dictionary
  actions use ZenOS's classifier when present; the inline tap guard only
  compensates for ZenOS's post-hold tap suppression.
- SimpleUI: a Quick Action (`lexiread_open`) is registered through the
  documented external action API. It opens the same LexiRead surface; it does
  not change SimpleUI tabs, windows, or global settings.

Host state is per owner and released on close. A host being absent is a
supported configuration, not a degraded mode that changes LexiRead data.

Back restores the originating surface and its usable state. Close ends the current surface or session. Empty states explain the next action, if one exists. Errors say what happened and how to recover. Use the same label for the same action across surfaces and words that make sense to a reader. These are applications of status visibility, user control, consistency, and recognition. [Nielsen’s usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/)

Keep the page, word, and controls stable during updates. Use KOReader’s refresh mechanisms and refresh the changed region where its widget and device support it. Leave animation out of reader flows. Check apparent contrast, spacing, and collisions in the emulator. Verify ghosting, refresh feel, and actual touch or hardware-key ergonomics on the device.

## Skill selection

The previous workflow loaded four general UI skills for every UI change. Use the guide above for ordinary LexiRead work. For a focused question, consult the relevant section of one specialist skill. The target KOReader source decides what a widget can do, and this document sets the LexiRead product conventions.

| Existing skill | Use when | Local decision |
| --- | --- | --- |
| `koplugin-skill` | Changing native widgets, menus, lifecycle hooks, controls, storage, or emulator integration | Use its matching reference and the KOReader source for the target version. |
| `frontend-design` | Defining a new surface or an unfamiliar visual hierarchy | Use its brief and content principles. Stay within native KOReader controls and the monochrome reading environment. |
| `refactoring-ui` | Diagnosing spacing, scan order, grouping, or hierarchy on an existing screen | Use the grayscale and spacing principles with native widgets. Existing widget sizes and display density determine the spacing scale. |
| `web-typography` | Resolving a concrete type role, pairing, measure, or line-height problem | Use its reading principles with KOReader’s built-in faces and TextViewer capabilities. |
| `ux-writing` | Naming an action or improving a message, empty state, or confirmation | Use its copy patterns. Follow existing LexiRead vocabulary and localization conventions. |
| `find-skills` | A distinct capability is missing from the current tools | Use it for discovery. |

`frontend-design` and `refactoring-ui` overlap on hierarchy and spacing. Pick the one that matches whether the surface is new or already rendered. `web-typography` overlaps with both on scale and pairing. Read it when typography is the decision under review. `ux-writing` and the host’s `ux-copy` cover the same copy work. Use the one available in your environment when wording is the main problem. KOReader’s native toolkit supplies the widget layout, supported rich-text styling, focus, and feedback conventions in each case.

Use the [native evaluation rubric](product-quality.md#native-evaluation) for ordinary UI review. The host’s `design-critique`, `heuristic-eval`, and `product-design:audit` overlap on general UX review. For a deeper question, use one focused lens such as `cognitive-walkthrough` for discoverability, `consistency-audit` for cross-screen conventions, or `failure-path-audit` for recovery. Evaluate contrast, focus, and touch through native controls and the actual renderer.
