---
name: lexiread-quality
description: Guide reader-facing changes, native UI evaluations, and release decisions for the LexiRead KOReader plugin.
---

# LexiRead quality

Start with the reader’s task and where they should land afterward. Before a behavior change, write an observable acceptance check for the intended outcome and the regression it should catch.

| Task | Read |
| --- | --- |
| Change or critique a screen, reading interaction, or UI copy | [Product design](../../docs/product-design.md) |
| Run verification, review a user journey, or decide release readiness | [Product quality](../../docs/product-quality.md) |

Read the applicable parts of `koplugin-skill` and the target KOReader version’s source for widget, lifecycle, and runtime decisions. Use [the skill audit](../../docs/product-design.md#skill-selection) when a specific design or review question needs another skill.

For a change that spans a reader journey or affects a release-critical path, use the independent evaluator workflow in the quality guide. Give the evaluator the acceptance criteria, native evidence, and candidate build. Use a fresh read-only evaluator when available, or obtain separate human review for the independent check. Label a same-agent review as such.

Fix in-scope failures and rerun the failing checks. Report the commands, observed results, screenshot paths where relevant, and any checks still missing. Keep a release in draft until the release evidence supports publication.
