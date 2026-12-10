---
name: lexiread-quality
description: Guide reader-facing changes, public README documentation, native UI evaluations, and release decisions for the LexiRead KOReader plugin.
---

# LexiRead quality

Start with the reader’s task and where they should land afterward. Before a behavior change, write an observable acceptance check for the intended outcome and the regression it should catch.

| Task | Read |
| --- | --- |
| Change or critique a screen, reading interaction, or UI copy | [Product design](../../docs/product-design.md) |
| Run verification, review a user journey, or decide release readiness | [Product quality](../../docs/product-quality.md) |

Read the applicable parts of `koplugin-skill` and the target KOReader version’s source for widget, lifecycle, and runtime decisions. Use [the skill audit](../../docs/product-design.md#skill-selection) when a specific design or review question needs another skill.

For a change that spans a reader journey or affects a release-critical path, use the independent evaluator workflow in the quality guide. Give the evaluator the acceptance criteria, native evidence, and candidate build. Use a fresh read-only evaluator when available, or obtain separate human review for the independent check. Label a same-agent review as such.

## README and release documentation

Treat `README.md` as a public release artifact. Update it for every stable release or prerelease before the release can be marked ready. Also update it in the same change as a user-visible feature change when the behavior it describes has changed.

Write the English README for a GitHub visitor deciding whether LexiRead fits their reading. Begin with the reader's need and what the plugin does. Explain who it suits and why through observable behavior rather than claims about learning speed or retention. Use this reader path:

1. Lead with the specific reading problem and one sentence about the plugin.
2. Show a real interaction with a screenshot or compact text illustration.
3. Explain why readers use it: in-page help, context-bound vocabulary, offline review and control over reading settings.
4. Group features by reader task, not module, and link detailed settings or provenance documents instead of duplicating them.
5. Document supported formats, dictionaries, hint sources, privacy and network use. State limitations that change whether someone should install it.
6. End with install and update paths, documentation links and applicable source and data licenses.

Before each release, check `_meta.lua`, the release tag, the candidate evidence and the installation target together. The README must show the version, Beta or stable channel, KOReader target and install links for the intended candidate. Use tag-specific links when the README describes a prerelease; a generic `releases/latest` link selects the latest stable release. Distinguish the stable alternative and the updater's channel policy when they differ. Preserve applicable upgrade warnings.

Validate public-facing feature claims against the current implementation and evidence for the exact candidate. Correct statements about interface contents, automatic versus dictionary-supplied text, lookup recording and setting-dependent behavior. Describe the actual screenshot in the alt text and caption only configurations that were observed. For UI, host or physical-device support, retain the evidence and coverage limits governed by the product quality guide. Do not imply that untested devices or formats work. Keep local test dictionaries, private paths and Longman entry text out of the README.

## Verification and publication

Fix in-scope failures and rerun the failing checks. Report the commands, observed results, screenshot paths where relevant, and any checks still missing. Keep a release in draft until the release evidence supports publication. Once the applicable gate is green, follow [automatic merge and publication](../../docs/product-quality.md#automatic-merge-and-publication) on the exact merged candidate, without requesting another owner approval.
