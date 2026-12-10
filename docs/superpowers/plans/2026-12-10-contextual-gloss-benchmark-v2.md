# Contextual gloss benchmark implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans after the owner approves this plan. Steps use checkboxes for tracking. Preserve the historical experiment and all unrelated work.

**Goal:** Compare reliable offline sense selection for already-selected words on a new dataset of about 3,000 occurrences, then expand to several thousand distinct lemmas and more occurrences.

**Architecture:** Keep the frozen historical study unchanged. Add a versioned study pipeline around the existing native capture, tokenizer, scorers and provenance tools. Sample painted baseline occurrences before WSD filtering; label gloss acceptability without showing predictions; compare the default, confidence/fallback and top-score policies on the same cases and page cap. Teacher/reviewer services are offline-study boundaries, never runtime dependencies.

**Tech stack:** Lua/LuaJIT and KOReader; Python standard library and existing test harness. Any emulator, runtime binary, source corpus or external model service requires a separate availability, provenance and license check before use.

**Spec:** [Contextual gloss benchmark](../specs/2026-12-10-contextual-gloss-benchmark.md)

## Global constraints

- Do not change which words are eligible, ranked, painted or marked Known/Hidden, their layout limits, or lookup counts. WSD applies only to already-selected occurrences.
- Do not merge, release or enable WSD in stable. Experimental packaging must not be mistaken for a release candidate; the existing packager includes experimental plugin Lua.
- Keep previous corpus, labels, scores, thresholds and report immutable. Never tune on the old or new final. Any old-final replay is a separately named post-hoc diagnostic only after explicit authorization, never a replacement for prior results or a new holdout.
- Preserve a common preregistered paired denominator and assess exact displayed glosses symmetrically. Report missing, ambiguous, teacher failures and fallback explicitly.
- Target about 3,000 occurrences first. Complete the subsequent expansion to several thousand distinct lemmas with more occurrences and separately measured held-out coverage; do not substitute inventory size for tested coverage.
- Prefer Bioturing K3.1 Pro as teacher and 6.2 Sol as independent reviewer. Verify actual model identity/access before use; do not substitute silently. Review initial batches, then seeded random samples and hard/disputed cases separately. AI agreement is not human validation.
- Freeze book rights, source identity, seeds, sampling weights, source/runtime hashes, splits and annotation protocol before the affected collection or scoring. Source list, split sizes and provider costs need owner approval before collection or external submission.
- Retain 128 KiB sense-data, 512 KiB added post-GC Lua heap, 12 scoring operations/page and 2 ms p95 target on physical readers. Emulated target ISA and desktop timing are separate evidence, not proof of device performance.
- Put private books, excerpts, prompts containing excerpts, labels, predictions and logs in `.lexiread-local/`; do not commit them. No runtime network or heavy dependency.
- Test-first for behavior. After each complete edit batch run the smallest relevant checks, including named edge cases; preserve the earlier experiment and report skipped checks. Commit only task-owned changes via the eval `commit` namespace.

## Review focus

1. A candidate longer than the default must not change which occurrence IDs are painted; an unfit replacement falls back.
2. A final case once captured in a prior reserve or boilerplate must not enter the new holdout, even across books or editions.
3. A `missing_sense` case with a judgeable default must remain in the common paired denominator when all emitted glosses are judgeable.
4. More than 12 painted occurrences on one page must produce the same capped decisions and overflow fallback in quality and performance runs.
5. A teacher failure or ambiguous label must remain eligible for a preselected random QA sample; targeted hard-case QA must not bias the random disagreement estimate.
6. An accented target or invariant noun must not become a partial ASCII cue or false morphological overlap; useful inflection equivalences must remain.

## File and artifact map

| Owner | Responsibility |
| --- | --- |
| `lexiread.koplugin/lexiread/wsd/tokens.lua`, `lexiread.koplugin/lexiread/lesk.lua`, `tools/lesk/build_senses.py` | One compatible WSD token/normalization contract at runtime and offline; preserve frozen artifacts. |
| `tools/wsd/corpus.py`, `tests/real_book_sweep.lua`, `tests/lesk_baseline.lua` | Reuse source parsing and native observation; add a distinct v2 study path, not a change to stable selection. |
| `tools/wsd/annotate.py`, `tools/wsd/assemble.py` | Reuse blocking/hash concepts; v2 labels must support per-gloss verdicts, independent review and QA sampling. |
| `tools/wsd/tune.py`, `tools/wsd/compare.py`, `tools/wsd/final.py` | Historical evaluator remains intact; v2 owns paired policy evaluation, freeze and versioned outputs. |
| `tests/lesk_native.lua`, `tools/wsd/native_summary.py` | Existing native probes inform a v2 matched page/performance harness; old logs remain historical. |
| `tools/wsd/study_v2.py`, `tools/wsd/annotate_v2.py`, `tools/wsd/evaluate_v2.py`, `tools/wsd/identity_v2.py` | Versioned study contracts, annotation/QA, evaluation and provenance. Reuse compatible existing helpers rather than copying them. |
| `tools/wsd/inventory_v2.py`, `tools/wsd/score_v2.lua`, `tools/wsd/score_v2.py`, `tools/wsd/native_adapter_v2.lua` | Explicit new-study inventory/weights and shared batch/native policy dispatch; historical fixed-inventory entry points stay intact. |
| `tests/wsd_*_v2.py`, existing `tests/wsd_tokens.lua` and `tests/lesk.lua` | Synthetic, deterministic tests; no private-data dependency in CI. |
| `.lexiread-local/wsd-v2/` | Local approved study config, manifests, review blocks, model responses, scores and reports; never tracked. |

## Task 1: Verify execution boundaries and preserve evidence

**Files:** inspect `docs/wsd-experiment.md`, `tools/wsd/score.py`, `tools/wsd/final.py`, `tools/lesk/sample.py`; tests `tests/wsd_final.py`, `tests/wsd_score.py`.

**Contract:** Frozen study outputs remain byte-for-byte untouched. `study_v2` writes only to a new study directory and fails if an output already exists. Model, binary or source identity must be observed, not inferred from a label.

- [ ] Record the historical commit/config and private artifact locations without copying book text into tracked files. Inventory current worktree changes without staging unrelated files.
- [ ] Before any batch or paid call, run separate synthetic-only preflights for K3.1 Pro on Bioturing and reviewer 6.2 Sol. Verify actual provider/model IDs, schema, usable throughput, independent fresh sessions, permitted payload fields, provider retention/training settings, rights to transmit both excerpt and gloss, and per-phase cost caps; do not expose credentials or private prompts. If unavailable, block real labeling without silently changing models; synthetic work can continue.
- [ ] Verify availability and identity of KOReader/LuaJIT runtime, target model/firmware/ABI candidates and emulation tooling without installing or downloading anything. Inspect upstream master divergence before any later integration decision; do not merge during this plan.
- [ ] Before collection, present the owner with the proposed source list, rights, per-split/stratum counts, random-QA probabilities and expected service cost. Define challenge strata from evidence, with an unknown-difficulty bucket; never infer rare/archaic from `specialist`. Freeze the approved values and a seed into a new local v2 study config. If approval or rights are missing, leave that collection blocked.

## Task 2: Fix WSD normalization with behavioral regressions

**Files:** modify only WSD experiment `lexiread.koplugin/lexiread/wsd/tokens.lua`, `lexiread.koplugin/lexiread/lesk.lua`, `tools/lesk/build_senses.py` and directly affected WSD data builders/tests; tests `tests/wsd_tokens.lua`, `tests/lesk.lua`, `tests/wsd_lexical.py` and affected IDF tests.

**Contract:** Runtime context tokenization, comparative retokenization and offline signature generation agree on normalization and byte offsets. Preserve unambiguous inflection equivalence without making unrelated words equal. Regenerated data is new-study data; do not rewrite frozen metrics.

- [ ] Write tests first: `berries` matches `berry`; `deposited` matches `deposit`; context `local news` must not create overlap with unrelated `new`; a `new` target must not discard `news`. Invariant `species`/`series` preserve same-word overlap; do not assert that an internal stem must be a dictionary lemma. Treat noun `analysis`/`analyses` separately from verb ambiguity.
- [ ] Add tests first for whole `naïve` and `café` cues and original UTF-8 byte spans, accent-initial target, curly apostrophe, and offline/runtime parity. Through both Simplified Lesk and a comparative scorer, with and without curly apostrophes, assert positive whole-cue scores and no false `na`/`caf` fragment overlap. Assert corresponding generated signature and phrase behavior. Existing 512-byte and repeated-occurrence behavior must remain covered.
- [ ] Implement a documented source-backed normalizer and UTF-8-aware token policy using existing capabilities where possible. If a character cannot be handled, skip the complete token and report it; never emit misleading fragments. Do not change the stable word-label selection module being worked on separately.
- [ ] Regenerate only new-version signature, IDF and collocation artifacts from pinned lexical sources. Verify relevant Lua `wsd_tokens` and `lesk` suites and `python3 tests/wsd_lexical.py`, plus relevant IDF suites. Confirm clean frozen historical sources remain available from their recorded commit. Record no new claims about old final scores.

## Task 3: Execute WSD tests in CI without private data

**Files:** modify experiment-branch `.github/workflows/check.yml` or add a scoped experiment workflow; use `tests/run.lua`, existing `tests/wsd_*.lua` and Python tests.

**Contract:** CI executes, rather than only compiles, portable scoring, normalization, fallback and provenance regressions. It never reads private books, teacher credentials or final labels. KOReader-native tests stay separately identified as requiring a runtime.

- [ ] Identify the existing synthetic suites that work with the available Lua runtime; execute at least `wsd_tokens`, `wsd_policy`, `wsd_weighted`, `wsd_bm25`, `wsd_cosine`, and the corresponding pure Python annotation/evaluation tests. Add a controlled environment setup only when the chosen suite requires it; follow dependency vetting before adding actions or packages.
- [ ] As Tasks 4-10 land, add their portable v2 sampler, annotation, identity/freeze, evaluator, expansion and batch/native dispatch suites, plus one synthetic capture-to-report test, to the CI job. Native-dependent suites report separate status and never silently pass as portable checks.
- [ ] Add a discriminating workflow check: a deliberate scorer assertion failure must fail the WSD CI job. Run the exact workflow-equivalent scoped commands locally where available and record any CI-only environment gap. Do not ship the experimental ZIP as a stable package.

## Task 4: Build the painted-occurrence sampling frame

**Files:** create `tools/wsd/study_v2.py`, `tests/wsd_study_v2.py`, `tests/wsd_capture_v2.lua`, and `tools/wsd/run_capture_v2.sh`; reuse `tests/real_book_sweep.lua`, `tests/lesk_baseline.lua`, `tools/wsd/corpus.py` and `tools/lesk/sample.py` where contracts match.

**Contract:** `build_frame(observations, study_config) -> frame` represents every baseline-painted occurrence before WSD context or inventory filtering. Each record binds book/author, page, full-page baseline ordinal and first-12 cap eligibility, occurrence locator, surface, baseline gloss, layout, stratum, draw probability/weight and status. Preserve the original page ordinal even when only one occurrence is sampled. The frame is private; public fixtures are synthetic.

- [ ] Write tests first for two painted hints of the same lemma on one page, a missing context, a missing candidate inventory entry, deterministic seeded selection and an occurrence sampled alone that was originally 13th on its page. The 13th remains overflow fallback, not a new first scoring opportunity.
- [ ] Build a hash-bound index of raw pilot, reserve and final capture reports, including previously excluded or unused rows. Fail closed on any missing required capture instead of claiming an independent final. Test exact and normalized near-duplicate passages across books/editions and splits, including phase 1 captures when building phase 2. Reject boilerplate before the draw; log reasons/counts without excerpts.
- [ ] Implement the v2 capture producer/launcher and sampler using owner-approved per-book/page/stratum rules; record page/layout, target-byte status and inclusion probabilities when quotas change sampling. Freeze dev/validation/final by book/author and record seen versus unseen lemmas. Fail loudly on shortages; do not invent rows.
- [ ] Run `python3 tests/wsd_study_v2.py` and targeted existing `python3 tests/wsd_corpus.py` / `python3 tests/lesk_sample.py`; confirm native dry-run observation does not change lookup counts or the set of painted occurrence IDs.

## Task 5: Produce blind, multi-gloss teacher and QA records

**Files:** create `tools/wsd/annotate_v2.py`, `tests/wsd_annotate_v2.py`; reuse compatible review-block and hashing helpers from `tools/wsd/annotate.py` and `tools/wsd/verify_locked_reviews.py`.

**Contract:** `make_review_block(frame, inventory, seed) -> block` presents context first, followed by anonymized shuffled baseline/candidate glosses. Each presented gloss has an explicit `accept`, `reject`, or `unjudgeable` verdict, separate from case statuses such as `ambiguous`, `missing_sense`, missing context or teacher failure. `draw_qa(frame, seed, probabilities) -> ids` draws from the entire batch before seeing teacher outcomes.

- [ ] Write tests first for two equally acceptable glosses, all glosses explicitly rejected, one omitted verdict, an acceptable default with missing candidate sense, a non-evaluable default, shuffled gloss IDs, missing teacher output, blind independent reviewer and immutable input hashes. Teacher and reviewer must not receive model predictions.
- [ ] Test that a seeded QA draw can include failed and ambiguous cases; targeted hard cases are reported separately, with no double-counting in the random estimate. Record pre-adjudication agreement/disagreement and unresolved cases; do not silently force one gold ID.
- [ ] Implement model/provider/prompt/version provenance and explicit response validation. Run an initial limited teacher batch only after the approved rights/model gate; have 6.2 Sol check independently. On later batches run preselected random QA and targeted hard/disputed QA; stop and report if model identity/access changes or outputs cannot be validated.
- [ ] Run `python3 tests/wsd_annotate_v2.py`, `python3 tests/wsd_annotate.py` and `python3 tests/wsd_verify_locked_reviews.py`. Keep all real inputs, answers and logs local.

## Task 6: Compare the same glosses and occurrence denominator

**Files:** create `tools/wsd/evaluate_v2.py`, `tests/wsd_evaluate_v2.py`, `tools/wsd/inventory_v2.py`, `tools/wsd/score_v2.lua`, `tools/wsd/score_v2.py`, `tools/wsd/native_adapter_v2.lua` and their targeted tests; reuse applicable arithmetic from `tools/wsd/compare.py`, `tools/wsd/tune.py`, `tools/lesk/evaluate.py` without replacing historical entry points.

**Contract:** V2 runners load explicitly named, hash-bound v2 inventory and weights; batch and native paths share policy dispatch. `evaluate_paired(cases, predictions, frozen_config) -> report` uses the actual emitted gloss and the same preregistered judgeable case IDs for all three arms. Top-score resolves a zero or tied score deterministically; no candidates, invalid scores, overflow or an unfit replacement retain the baseline and report the reason. The cap uses the full-page baseline ordinal captured before sampling.

- [ ] Write tests first: default correct + alternative correct; default correct + alternative wrong; default wrong + alternative correct; change still wrong; explicit all-rejected versus omitted verdict; no candidate; `missing_sense` with judgeable default and candidate; jointly excluded unjudgeable gloss; and a sampled 13th occurrence that stays overflow fallback. Check a long candidate cannot displace a neighboring baseline hint.
- [ ] Add a synthetic end-to-end test with a lemma present only in a new inventory: it must reach both batch and native dispatch. A zero-score tie must select deterministically under top-score and fall back under confidence; both paths must agree on actual emitted glosses and fit/overflow.
- [ ] Assign final contexts and labels to a separate custodian. Expose model selectors only to pinned lexical sources and dev/validation artifacts; tuning must reject final paths. Freeze scorer, inventory, subset, policy, source and runtime, and produce a freeze receipt before final scoring or disclosure. Phase 1 final is also off limits for phase 2 tuning.
- [ ] Emit representative and challenge results separately: denominator, accuracy, chosen/replaced, replacement precision, wrong→right, right→wrong, wrong→wrong, fallback reasons, missing/ambiguous, weighted occurrence results and per-lemma/book results. Preregister operating points and report risk–coverage without choosing thresholds from final. Use seeded weighted paired cluster bootstrap by book and by lemma separately; disclose small-cluster limitations and keep targeted QA out of prevalence estimates.
- [ ] Run `python3 tests/wsd_evaluate_v2.py`, `python3 tests/wsd_compare.py` and `python3 tests/wsd_tune.py`. Do not choose a 90% or 95% target now; present observed trade-offs to the owner.

## Task 7: Bind source, data, model and runtime identities

**Files:** create `tools/wsd/identity_v2.py`, `tests/wsd_identity_v2.py`; consult existing `tools/wsd/score.py`, `tools/wsd/final.py` and `tools/wsd/sensitivity.py` without rewriting the frozen historical config.

**Contract:** `source_identity(repo, commit, paths) -> manifest` uses a documented canonical byte policy, checks the actual source tree against the named commit, and records runtime identity. `validate_prediction(method, expected_hash, artifact) -> None` fails for wrong method, content or common config hash.

- [ ] Write tests first for equivalent LF/CRLF checkout content, changed source with an unchanged commit label, mismatched runtime identity, swapped method files with a shared config hash, altered bytes and existing-output refusal.
- [ ] Record exact commit/tree, normalized source hash, lexical source/license hashes, input/split/label hashes, model/prompt identities, LuaJIT/KOReader and emulator versions. Fail closed on mismatch; do not change old hashes to make old outputs pass.
- [ ] Run `python3 tests/wsd_identity_v2.py`, `python3 tests/wsd_final.py`, `python3 tests/wsd_score.py` and `python3 tests/wsd_sensitivity.py`.

## Task 8: Benchmark the selected policies with bounded page work

**Files:** create `tests/wsd_page_v2.lua`, `tools/wsd/native_summary_v2.py`, `tests/wsd_native_summary_v2.py`; reuse `tests/lesk_native.lua`, `tools/wsd/native_summary.py`, `lexiread.koplugin/lexiread/lesk_observer.lua` where contracts match. The v2 probe must not use hidden final data for tuning.

**Contract:** Measure matching baseline/variant on the same painted occurrence IDs and layout. Cap before context extraction and scoring. Include cold first-use preparation, context, scoring, rendering/fit, cache, page work and memory baselines. A longer candidate that changes painted IDs must fall back to default.

- [ ] Write tests first for 13+ baseline-painted hints, an occurrence sampled alone that retains its original overflow ordinal, two occurrences of one lemma, changed document/page/layout, an unfit longer gloss that would displace a neighboring hint, cache hit/miss, invalid target byte and unchanged lookup counts. Verify exact painted-ID parity and overflow fallback for each policy using the shared Task 6 dispatcher.
- [ ] For Paperwhite 5 and a named Kobo model, preflight the specific firmware/ABI, matching ARM LuaJIT/runtime and sysroot, emulator and host. If a QEMU user-mode route is available, run synthetic ARM functional/parity suites against the same v2 inventory and scorer before using it as a performance proxy. Record tool versions, configuration, legal assets and failures; no emulator or QEMU timing proves physical-device equivalence. Only install dependencies after the project's dependency-vetting and approval gates.
- [ ] Run A/B interleaved p50/p95/p99 on matching workloads, including dense pages; separate cold load, context extraction, scoring, rendered page work and post-GC heap. Compare equal retained baseline/input objects and state what the harness adds. Device-only 2 ms gate remains unverified without a physical reader.
- [ ] Run `bash tests/windows.sh test wsd_page_v2`, `bash tests/windows.sh test wsd_observer` and `python3 tests/wsd_native_summary_v2.py` on the configured runtime. Report desktop, ARM functional/emulated timing and physical device as separate environments. A failure or skip is not a pass.

## Task 9: Collect and assess the first approximately 3,000 occurrences

**Files:** local `.lexiread-local/wsd-v2/` manifests, review blocks, predictions and report; tracked test fixtures only in `tests/`.

**Contract:** Three policies and every selected scorer use frozen source/config on the same evaluation cases. The final split is hidden from model selection and teacher outputs contain no algorithm predictions.

- [ ] After Task 1 source/split/cost approval, collect the preregistered representative and challenge datasets, targeting about 3,000 total occurrences. Report book/author/lemma/POS distribution, drawn/painted/extractable/inventory-covered counts, weights, exclusions and any deficit.
- [ ] Run the approved teacher and reviewer protocol, freezing inputs and adjudication evidence. Record AI-only limitations and random-versus-targeted disagreement separately; no unsupported claims of human validation.
- [ ] Tune and choose configurations on development/validation only; freeze before the final gate. Evaluate baseline, confidence/default and top-score using Task 6; do not reselect on final curves. Report all outcomes and grouped uncertainty without a preset accuracy gate.
- [ ] Capture matched performance evidence per Task 8 and present the trade-off and limitations to the owner. If a required model, source, emulator or physical reader is unavailable, mark that evidence missing rather than claiming readiness.

## Task 10: Expand to several thousand distinct lemmas

**Files:** extend v2 inventory/sampling/annotation/evaluation tools and targeted tests; record local v2 expansion manifest and report. Preserve historical 32-lemma experiment.

**Contract:** Source-backed offline inventory covers several thousand distinct lemmas; the evaluation has more occurrences than the first study and reports the number of distinct lemmas with eligible held-out, judgeable occurrences and candidate senses. A large inventory without evaluated coverage does not satisfy this task.

- [ ] Before phase 2 collection, survey attainable painted coverage and obtain separate owner approval for new sources/rights, more than phase 1's occurrence count, distinct candidate-covered judgeable held-out lemma minimum, book/author splits, reserve, strata, QA probabilities and teacher/reviewer cost caps. Freeze a new phase 2 manifest; no approval or missing historical/phase 1 capture index blocks independent-final claims.
- [ ] Write tests first for an approved minimum of 2,000 distinct evaluated lemmas: 1,999 fails and 2,000 passes; alias forms count once. Use the owner's approved minimum in the real manifest. Also test missing senses, multiple acceptable glosses, provenance, phase 1 final exclusion from tuning and separate offline/device coverage.
- [ ] Implement the explicit v2 inventory generator and batch/native runners from Task 6 with configurable bounds; retain historical generator and frozen study reproducibility. Generate from licensed lexical sources, validate POS and sense coverage, and track changed or absent word forms without changing word selection.
- [ ] Collect the larger occurrence corpus under the separately approved manifest and teacher/reviewer protocol, with new held-out books/lemmas, independent final custody and a freeze receipt. Report evaluated distinct lemmas separately from offline inventory and device subset.
- [ ] Measure candidate representations and device subsets within the unchanged 128 KiB / 512 KiB budgets; report coverage sacrificed by a subset and do not claim full on-device support from offline inventory size. Compare policies using the same v2 evaluator, run all v2 portable suites plus the synthetic capture-to-report integration check, and report uncertainty, harm and actual evidence limits.

## Task 11: Handoff and gate

**Files:** existing `docs/wsd-experiment.md` for public non-private conclusions; private v2 report and evidence under `.lexiread-local/wsd-v2/`.

- [ ] Independent reviewer checks dataset balance, teacher provenance, common denominator, split/leakage, no word-selection changes, runtime/ISA identity and reproducible hashes. Reconcile findings without rewriting historical results.
- [ ] Verify targeted suites after final code edits and preserve exact commands/results. Report unavailable AI model, ARM emulator, physical device, missing licenses or test failures as gaps, not passes.
- [ ] Publish only permitted code, synthetic tests and a non-sensitive summary when explicitly authorized; keep books, labels and logs local. Do not merge or release stable.
- [ ] Give the owner a decision table for confidence/default versus top-score and the default-only baseline, plus distinct lemma coverage, harmful replacements, evidence uncertainty and device-budget status. Ask separately before any stable integration.
