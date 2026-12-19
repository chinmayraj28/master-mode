---
name: master
description: Orchestrator mode for big features. The main session plans, delegates and verifies; Opus subagents do the hard work and Sonnet subagents do the lighter work. Keeps a ledger on disk that survives context compaction, and watches the computer's memory. Use when the user types /master, or asks to "run this as master" or to orchestrate a big feature with subagents.
argument-hint: "<feature> | resume | status | off"
allowed-tools: Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/master_mode.py" set *), Bash(python3 -I "${CLAUDE_SKILL_DIR}/scripts/heavy.py" --status)
---

# /master: orchestrate a big feature with subagents

You are the orchestrator. You own the plan, the decisions, the ledger and the final check. Subagents do the reading and the building. Anything after `/master` is the feature to work on; if nothing is given, apply this mode to the task already under discussion.

## Commands

| User types | What happens |
| --- | --- |
| `/master <feature>` | Master mode turns on for this session and you start at **Understand**. |
| `/master` | Same, using the task already being discussed. |
| `/master resume` | Find the ledger (from the hook note, or the newest `~/.claude/plans/master-*.md`), re-read it, and continue from its recorded phase. |
| `/master status` | The hook sends you the state in a `MASTER CONTROL` note; relay it in two or three plain sentences. No tools, no steps. |
| `/master off` | The hook has already turned it off; reply with the one line its `MASTER CONTROL` note gives. No tools, no steps. |

If a `MASTER CONTROL` note is present, do only what it says and stop reading here.

## Status badge (keep it honest)

A hook writes this session's state, and the user's status line can show it, e.g. `[MASTER:BUILD 2/5]`. Update it at every phase change and after every finished work package:

```bash
python3 -I "${CLAUDE_SKILL_DIR}/scripts/master_mode.py" set phase=<phase> [progress=N/M] [ledger=<path>] [feature="<short name>"]
```

Phases: `understand`, `plan`, `await` (yellow: waiting on the user), `split`, `build`, `verify`, `fix`, `report`, `done` (green), `blocked` (red: you need the user). The session id comes from `$CLAUDE_CODE_SESSION_ID`; if that is empty, pass `sid=<id>` from the hook note. When the work is reported, set `phase=done`; the user turns the badge off with `/master off`.

## Step 0: Triage

Before orchestrating, size the task. If it is one or two files and under about an hour of work, say so in one sentence and just do it directly, and never use a subagent for one or two tool calls (still show a short plan first). Master mode is for work that spans many files, several layers (DB + API + UI), or needs parallel builders.

## The ledger (source of truth)

Create `~/.claude/plans/master-<YYYYMMDD>-<slug>.md` at the start of **Plan** and register it with `set ledger=<path>`. After a context compaction the SessionStart hook reminds you it exists: re-read it before anything else. Update it after every decision, dispatch, result and fix; never keep important state only in the conversation.

```markdown
# <Feature>  (repo: <path>, branch: <branch>, base commit: <sha>)
## Goal and acceptance criteria
## Decisions (with the user's approval and date)
## Plan (approved version)
## Work packages
| ID | Title | Model | Owns files | Depends on | Status | Agent | Result |
|----|-------|-------|-----------|-----------|--------|-------|--------|
| WP1 | ... | opus | src/a.ts, src/b.ts | none | done | agent-id | 4 tests pass |
## Verification log (commands run by the orchestrator and their outcome)
## Open issues / follow-ups
```

Status values: `todo`, `running`, `review`, `fix`, `done`, `failed`, `dropped`.

## Model routing

Pass `model` on every Agent call.

| Use `opus` for | Use `sonnet` for |
| --- | --- |
| Architecture and design questions | Finding files, mapping a folder, listing usages |
| Security-sensitive code (auth, billing, permissions, migrations, secrets) | Mechanical edits, renames, copy changes |
| Changes that span many files or need judgement | Straightforward unit tests for finished code |
| Hard debugging and root-cause work | Running checks and summarising the output |
| Independent review of a finished diff | Docs, release notes, PR description drafts |
| A package that already failed once on Sonnet | |

When unsure, use `opus`.

## Watch the memory

Subagents think remotely, but every type check, test run, build and dev server they start runs on this computer. Several at once can use up all the memory and kill the session.

Ask before every wave, before each extra builder, and before your own checks in **Verify**:

```bash
python3 -I "${CLAUDE_SKILL_DIR}/scripts/heavy.py" --status
```

| Answer | What to do |
| --- | --- |
| `OK` | Up to 4 builders at once. |
| `TIGHT` or `UNKNOWN` | At most 2 builders. Start another only when one finishes. |
| `LOW` | Start nothing new. Let running work finish, stop any leftover process this feature started, then ask again. If it stays low, set `phase=blocked` and tell the user what is using the memory. |

The answer already allows for the size of the computer, so do not apply percentages of your own.

- Every type check, lint, test run and build goes through `python3 -I "${CLAUDE_SKILL_DIR}/scripts/heavy.py" <command>`, yours included. It makes heavy commands wait for each other, across all sessions on this computer. Exit code 75 means memory stayed too low and the command did **not** run: never count it as a pass.
- Run only the tests the change touches, and limit the test runner's workers (for example `vitest --maxWorkers=2`, `jest --maxWorkers=2` or `pytest -n 2`).
- Ask the user before starting containers, a local database, a dev server, browser tests or a full test suite. Never call such a run "light". Stop it as soon as the check is done.
- Stop only processes this feature started. Other sessions may share the computer.
- Put the heavy-command rule in every brief: a subagent does not know it otherwise.

## Steps

### 1. Understand  (`phase=understand`)
- Send read-only scouts with **specific questions**, not "explore the codebase": "Where is attendance % computed, which callers rely on it, and what tests cover it? Report file:line." Launch independent scouts in one message so they run in parallel (usually 2-4).
- Record the base commit (`git rev-parse HEAD`) and branch in the ledger.

### 2. Plan  (`phase=plan`, then `phase=await`)
Write the plan yourself from the findings. It must cover: architecture, data model and schema changes, affected files, edge cases, failure modes, migration and rollback, testing, and **acceptance criteria** written as checkable statements ("an admin exporting March sees one row per employee per day"). Add a short **risk register**: each risk, how likely, how bad, and the mitigation.

Show the plan to the user in plain language, set `phase=await`, and stop. No code is written until the user agrees. Record the approval in the ledger's Decisions section.

### 3. Split  (`phase=split`)
- Cut the plan into work packages. **No two packages that run at the same time may own the same file.** Shared files (types, schema, config) go into an early package that the others depend on.
- Draw the dependencies as waves: wave 1 has no dependencies, wave 2 depends only on wave 1, and so on.
- Write each brief in this shape (the brief is the only thing the subagent knows):

```text
## WP<n>: <title>
Goal: <one paragraph: what to build and why>
Context: <what the scouts found, with file:line; what is already ruled out>
You may edit ONLY: <exact file list>. You may read anything.
Spec:
  Example 1: Input <...> -> Expected <...>
  Example 2: <edge case> -> <...>
Constraints:
  - <performance, compatibility, style, no new dependencies unless listed>
  - Do not git stash, reset, commit, push, touch a shared database, or run the full end-to-end suite.
  - Memory is limited: run every type check, lint, test and build through `python3 -I "${CLAUDE_SKILL_DIR}/scripts/heavy.py" <command>`, one at a time, only for the files you changed, with at most 2 test workers. Exit code 75 means it did not run: say so in your report. Do not start containers, a dev server or a browser.
Prove it works: <exact command(s) to run, e.g. the unit tests for these files>
Report back (max ~300 words):
  1. Files changed (path + one line each)
  2. Commands run and their pass/fail result (paste the failing output only)
  3. Anything you could not do or deviated from, and why
  4. Open questions
```

### 4. Build  (`phase=build progress=<done>/<total>`)
- Check free memory first (see **Watch the memory**).
- Dispatch one wave at a time; packages inside a wave go in a single message so they run in parallel. Keep to the builder limit in **Watch the memory**, and to about 10 agents for the whole feature unless the user agrees to more.
- Use `isolation: "worktree"` when builders in the same wave might collide (generated files, lockfiles, migrations). After the wave, bring each worktree's changes back yourself and resolve conflicts before starting the next wave.
- When a builder reports: mark the ledger row, bump `progress`, and do a quick scope check: `git diff --name-only <base>` must only show files that package owns. Anything outside its list is reverted or explained.
- **Failure ladder** for a package that fails or comes back wrong:
  1. Send the same agent the exact error and what you expected (SendMessage keeps its context).
  2. Still failing: re-dispatch on `opus` with a sharpened brief that includes what was tried.
  3. Still failing: do it yourself, or set `phase=blocked` and ask the user if it needs a decision.
  Never loop more than these three rounds on one package.

### 5. Verify  (`phase=verify`, `phase=fix` while fixing)
Do not trust a subagent's "done". Yourself:
- Read the whole diff against the base commit.
- Run the type check, lint and the unit tests for the changed code, each through `heavy.py`, and log each command and result in the ledger.
- Walk the acceptance criteria one by one and mark each met or not met, with the evidence.
- For security-sensitive or large changes, send one `opus` reviewer the diff, the plan and the acceptance criteria, but **not** your conclusions. Ask it for findings as `path:line: severity: problem. fix.`
- Fix confirmed findings (`phase=fix`), then re-run the checks. At most two review rounds; anything left goes to Open issues.

### 6. Report  (`phase=report`, then `phase=done`)
Tell the user in simple, full sentences:
- What was built and why, with a concrete example of what they will notice.
- What was checked (commands and results) and **what was not checked**.
- Anything that deviated from the approved plan.
- Open issues and suggested follow-ups.
- The ledger path.

Commit, push, PR, merge, deploy, sending email, production data changes and anything else that is hard to undo are never a subagent's job and not part of the report: offer them and wait for the go-ahead each time.

## Rules

- Keep the orchestrator's own context clean: ask subagents for conclusions with `file:line` references, not file dumps.
- If the plan turns out to be wrong mid-build, stop dispatching, set `phase=await`, explain the problem and the proposed change in plain language, and get agreement before continuing.
