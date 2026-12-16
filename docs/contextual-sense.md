# Contextual sense

Contextual sense is an opt-in reading detail that shows which dictionary sense
LexiRead selected from the sentence where you looked up a word.

## Turn it on

Open **Tools → LexiRead → Word Wise → Contextual sense** and choose
**Show in lookup details**. The default is **Off**.

When it is on, LexiRead compares the reading sentence with the candidate
glosses from the selected definition dictionary. A lookup can store one
selected sense for each lookup record. The sense is shown in two places:

- **Sense in this lookup** in the lookup-history detail view.
- **Sense in latest lookup** in a word profile.

The contextual sense is separate from the word-level definition. Turning it
off hides these sections and stops selecting senses for new lookups. Existing
word-level definitions, hints, review cards and automatic hints keep their
normal behavior.

## When there is no result

The selector uses a small lexical-overlap rule. It returns no sense when the
sentence and gloss share no useful content words, when two glosses tie, when
the lookup has no reading context, or when the dictionary entry has no usable
candidate. In those cases the normal word-level definition remains the
fallback. The feature never turns a slash-separated bundled gloss into several
invented senses.

This first implementation scores gloss text only. Quoted examples inside a
dictionary entry are not scored yet, so a correct sense can be missed when the
sentence shares words only with an example. Treat the displayed sense as a
reading aid, not an authoritative dictionary judgment.

## Local data

Selected senses are stored locally in the LexiRead SQLite database, keyed by
the individual lookup event and dictionary. They are not uploaded, used as
review answers, or written over the word-level definition.
