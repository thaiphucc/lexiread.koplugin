---
name: agent-handoff
description: Create a self-contained prompt for another agent to continue the current LexiRead task.
disable-model-invocation: true
---

# Agent handoff

Use this skill only when the user explicitly invokes `agent-handoff`. Produce one copy-ready prompt in chat. Do not create a handoff file and do not continue the interrupted implementation.

The invocation authorizes a local checkpoint commit of complete, verified work when that work can be isolated safely. It does not authorize a push, cleanup, a work-in-progress commit, or changes to unrelated user work.

## 1. Collect the current state

Inspect the live workspace instead of reconstructing it from memory.

- Restate the mission, acceptance criteria, scope, and non-goals from the user and current task.
- Read `AGENTS.md` and identify the task-relevant skills the replacement agent must load.
- Record the absolute repository path, branch, HEAD, staged paths, unstaged paths, and untracked paths.
- Inspect the staged and unstaged diffs for changed files. Separate complete work from partial edits.
- List active jobs and processes with their job ID or PID, command, observed status, log path, last meaningful result, and continuation command.
- Read existing logs when needed. Leave task processes running unless the user explicitly asks to stop them.
- Record verification already run: exact command, observed result, and what it proves. Mark anything not observed as `unknown`.

Account for every changed path and active process. Keep private assets such as `.lexiread-local/`, credentials, and dictionary sources out of the prompt; record only the path and handling constraint.

## 2. Create a checkpoint only when it is safe

A checkpoint is safe only when all of these are true:

- The changes form one complete logical slice.
- Focused verification is green from evidence already collected, or a cheap focused check can be run now.
- The exact files or hunks can be isolated without including partial, unrelated, or user-owned changes.
- The diff contains no secrets, private local files, generated output, or copyrighted dictionary content.
- The index does not contain unrelated changes that would be swept into the commit.

When safe, stage only the checkpoint paths or hunks, inspect the staged diff, and create one conventional local commit. Use the harness selective-commit mechanism when available. Never use `git add -A`, `git add .`, `git commit -a`, amend, reset, clean, stash, or push.

When no safe checkpoint exists, preserve the index and working tree exactly as they are. Record the latest HEAD, all uncommitted paths, and why the work was not committed.

After either outcome, refresh HEAD and Git status so the prompt describes the state the next agent will actually inherit.

## 3. Write the handoff prompt

Write the prompt in the user's language. Use this structure and replace every placeholder with observed facts:

```text
You are continuing a LexiRead task in <absolute repository path>.

## Mission
<Original goal, acceptance criteria, scope, and non-goals.>

## Current state
<One concise paragraph: what works, what is incomplete, and where work stopped.>

## Completed and verified
- <Completed change, files, and exact verification evidence.>
- <Completed change, files, and exact verification evidence.>

## Decisions and constraints
- <Decision or invariant that must survive the handoff.>
- <Rejected approach only if it prevents the next agent from repeating it.>
- Read <absolute AGENTS.md path> first. Load <task-relevant skill names or paths>.

## Git state
- Branch: <branch>
- HEAD: <full or short SHA and subject>
- Checkpoint created by this handoff: <commit SHA, message, exact paths, verification> OR <none, with reason>
- Staged: <paths or none>
- Unstaged: <paths or none>
- Untracked: <paths or none; mark private paths without disclosing contents>

## Active processes
- <Job ID/PID, command, observed status, log path, last result, and how to continue.>
- <If none: "None observed at handoff.">

## Next actions
1. <First concrete action, including the file or symbol.>
2. <Next action, including the focused verification command.>
3. <Remaining acceptance check or UI inspection.>

## Verification and known gaps
- <Commands already run and observed results.>
- <Failing or unrun checks, coverage gaps, and exact next command.>
- <Untested hosts, displays, sizes, orientations, or themes relevant to a UI change.>

## Operating rules
- Preserve all remaining staged, unstaged, and untracked work.
- Do not push or commit incomplete work.
- Leave recorded processes running unless the user asks otherwise.
- Do not repeat completed work unless new evidence invalidates it.
- If blocked, report the exact command, observed failure, and smallest missing fact.

Start by inspecting <specific files, Git state, process status, or log>, then continue with Next actions.
```

Keep only history that affects the next action. Omit transcripts, repeated tool output, and abandoned exploration that no longer constrains the work. Use `unknown` plus the inspection command when a fact cannot be observed; never invent a status or result.

## 4. Final quality gate

Before sending, confirm:

- The replacement agent can identify the mission, repository, HEAD, changed files, checkpoint result, active processes, and first action without reading the old conversation.
- Completed work is separated from pending work.
- Every verification claim names the command and observed result, or is marked unknown.
- The prompt preserves private-data and repository invariants.
- The prompt does not instruct a push, destructive Git command, process kill, or commit of partial work.
- The response contains only one fenced `text` prompt and no handoff file was created.

## Common mistakes

| Mistake | Correction |
|---|---|
| Handing checkpoint work to the next agent | Decide and create the safe checkpoint before writing the prompt. |
| Committing the whole working tree | Stage only the isolated complete slice; preserve partial work. |
| Creating a WIP commit because quota is low | Record HEAD and uncommitted paths when no safe checkpoint exists. |
| Stopping a running test to tidy the handoff | Record its status, log, and continuation command; leave it running. |
| Dumping the full conversation | Keep decisions, evidence, current state, and next actions. |
| Reporting a test as passing from memory | Cite the exact command and observed result, or mark it unknown. |
| Copying private notes into the prompt | Record the private path and handling rule only. |
