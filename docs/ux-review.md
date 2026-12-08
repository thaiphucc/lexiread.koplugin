# UX review from native KOReader probes

> Historical first-pass review. The labels and layouts it describes were redesigned after the independent HCI audits; the current specification is [the redesign](redesign.md), with detailed artifacts under [docs/hci](hci/). The screenshot paths and native probe commands remain valid.

Reviewed through the real Linux KOReader 2026.07.1 GUI under WSLg at 600×800, not from mockups. Each probe starts from a disposable profile and writes PNGs plus a log under `.lexiread-local/ux/<profile>-probe.*/`.

## Surfaces exercised

1. Reading page, long-press lookup, dictionary popup.
2. Word profile and lookup timeline.
3. Word Wise hint above and below the word, the underlined word, and tapping either target.
4. Second EPUB with the same vocabulary.
5. This book and the vocabulary library.
6. Review card, reveal, and grade.

Captured files: `01-dictionary.png` through `10-review-answer.png`. The probe logs end with `LEXIREAD NATIVE PASS`.

## Findings and changes

- **Popup actions.** **I already know this word** is a direct, full-width row. **Lookups: n · Details** is the second full-width row and is visibly tappable. Both fit without clipping at 600 px. This matches the product decision and the earlier screenshot review.
- **Word profile.** Lookup history is the first action, followed by status actions and Close. The three-column status row fits at the test width. The dialog intentionally stacks over the dictionary popup; the native modal owns input, so the popup behind it is not tappable.
- **Timeline context.** The native `extendXPointersToSentenceSegment` returned a large slice including the book title, chapter heading, multiple sentences and the next paragraph. The timeline and review now keep only the sentence containing the looked-up word after stripping the known book and chapter titles. This removed duplicated titles and the misleading extra context.
- **Review answer.** The answer card now shows the word, the short gloss, the dictionary source, and one clean reading-context sentence. Grades are Again, Hard, Good and Easy; the probe confirms the saved review count and future due date.
- **Word Wise width.** A real 56-byte `en-en` gloss did not fit the original near-word width and the hint was dropped. Placement now tries the available faces and truncates at a word boundary with an ellipsis, so a long real-dictionary gloss still renders instead of disappearing. The stored hint is unchanged; only the painted text is shortened further when required.
- **Below-word placement.** With underline enabled, the hint used to collide with the underline and disappear. It now starts below the selection box, and the probe taps it successfully above and below the word.
- **Tight lines.** On the second book's first line the below-word gloss is legitimately dropped because the next line leaves no room. The cross-book probe switches to the above position; this is the published space-first rule, not a regression.
- **Q/W/E/R boxes.** The vocabulary library and This book menus show keyboard-shortcut squares. KOReader adds these when `Device:hasKeyboard()` is true; the WSL emulator reports a keyboard. They are native menu affordances and are absent on touch-only readers. LexiRead does not draw them.
- **Hint source.** The popup's first dictionary and the LexiRead hint source can differ. The popup keeps KOReader's native dictionary order; the hint uses the selected LexiRead source. The probe checks the result's dictionary name rather than the popup title. A future UI may label the hint source, but the current popup does not invent a false match.

## Remaining real-device checks

The Windows matrix cannot measure E Ink contrast, ghosting, refresh cost, real touch latency, or the ergonomics of a 6-inch reader. Test the packaged ZIP on the target reader with both hint positions, a long `en-en` gloss, dark mode, a large font and both orientations. These remain device checks, not release claims.
