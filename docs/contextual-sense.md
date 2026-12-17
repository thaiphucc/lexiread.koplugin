# Contextual sense

Contextual sense is an opt-in reading detail that shows which dictionary sense
LexiRead selected from the sentence where you looked up a word.

## Turn it on

Open **Tools → LexiRead → Word Wise → Contextual sense** and choose
**Show in lookup details**. The default is **Off**.

When it is on, LexiRead compares the reading sentence with candidate glosses
from the selected definition dictionary. The scorer uses the gloss text, the
synonym labels before a sense dash, and quoted dictionary examples as
evidence. The displayed sense remains the clean gloss text; example lines are
not shown. A lookup can store one selected sense for each lookup record. The
sense is shown in two places:

- **Sense in this lookup** in the lookup-history detail view.
- **Sense in latest lookup** in a word profile.

The contextual sense is separate from the word-level definition. Turning it
off hides these sections and stops selecting senses for new lookups. Existing
word-level definitions, hints, review cards and automatic hints keep their
normal behavior.

## When there is no result

The selector uses a small lexical-overlap rule. It returns no sense when the
sentence shares no useful content words with the gloss or its evidence, when
two candidates tie, when the lookup has no reading context, or when the
dictionary entry has no usable candidate. In those cases the normal
word-level definition remains the fallback. The feature never turns a
slash-separated bundled gloss into several invented senses.

The scoring rule is still heuristic and does not understand the full context.
A correct sense can be missed when it shares no content words with the
sentence, or when two senses tie. Treat the displayed sense as a reading aid,
not an authoritative dictionary judgment. In a small local probe with 20
manually chosen contexts from a real `en-en` StarDict dictionary, the selector
chose 16 guesses, left 4 fallbacks, and made 0 wrong selections. One case
(`bass`, fish context) had no fish sense in the returned dictionary entry, so
the evaluable subset was 16/19 correct with 3 fallbacks. A second 33-context
probe over 17 other ambiguous words chose 25 senses, left 8 fallbacks, and made
0 wrong selections. Both are manual sanity probes, not statistically adequate
benchmarks.

## Local data

Selected senses are stored locally in the LexiRead SQLite database, keyed by
the individual lookup event and dictionary. They are not uploaded, used as
review answers, or written over the word-level definition.
