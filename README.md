# Master Mode

**Type `/master` and Claude Code stops being one worker and becomes the lead: it plans a big feature, hands the pieces to a team of subagents, and checks their work itself.**

One long session that does everything fills up with file dumps, forgets its own plan and marks its own homework. Master Mode keeps the main session for the plan, the decisions and the final check. Opus subagents do the hard parts, and Sonnet subagents do the lighter ones.

![Master Mode planning a feature, running builders side by side and checking the result](assets/demo.gif)

<sub>Nine moments from one real session, which took about five minutes. Long file paths are shortened.</sub>

## Install

At the prompt of a Claude Code terminal session:

```
/plugin install master --marketplace chinmayraj28/master-mode
```

Or from your shell:

```
claude plugin install master --marketplace chinmayraj28/master-mode
```

It needs `python3` (3.9 or newer) and runs on macOS and Linux. It is tested on macOS. There is nothing else to install.

## Use

```
/master add CSV import, a monthly summary and budgets to this app
```

| Type | What happens |
| --- | --- |
| `/master <feature>` | Starts on that feature |
| `/master` | Starts on the task you are already discussing |
| `/master status` | Says where it is |
| `/master resume` | Picks up from its plan file |
| `/master off` | Turns it off |

If another command of yours is already called `/master`, use `/master:master`.

## How it works

1. **Understand.** A few read-only scouts answer specific questions about your code.
2. **Plan.** It writes a plan with edge cases, risks, rollback and checks that can be proved. **Then it stops and waits for your go.**
3. **Split.** The plan becomes packages. No two that run together may touch the same file.
4. **Build.** Builders run side by side, in waves. A package that fails gets at most three tries, then it stops and asks you.
5. **Verify.** The lead reads the whole diff, runs the checks itself and marks every promise in the plan met or not met. A builder's "done" does not count.
6. **Report.** What was built, what was checked, and what was **not** checked.

Pushing, merging, deploying and anything hard to undo stays with you. It offers, and you decide.

![The plan, waiting for approval](assets/plan.png)

### It does not lose the plan

The plan, decisions and results live in a file, the **ledger**, at `~/.claude/plans/master-<date>-<name>.md`. When a long chat is compacted, a hook reminds Claude that the ledger exists, so it reads it again and carries on.

### It does not eat your memory

Subagents think in the cloud, but every test and build they start runs on your computer. Several at once can use up all the memory.

So every heavy command goes through one small queue, `heavy.py`, shared by all your sessions. It looks at the free memory, scales to the size of your computer, and makes commands wait when there is no room. If memory stays too low, the command does not run, and it says so, so a skipped test is never counted as a passed one.

| Setting | Meaning | Default |
| --- | --- | --- |
| `HEAVY_MAX` | Most heavy commands at once | Half your CPU cores, 1 to 8 |
| `HEAVY_LOW_WAIT` | Seconds to wait when memory is nearly full | `90` |

Inside a container it sees the memory of the whole machine, not the container's limit.

## Show the phase in your status line

A plugin cannot set your status line for you. To see `[MASTER:BUILD 2/4]` under the prompt, type this in Claude Code after installing:

```
Add the badge from the master plugin to my status line. Its command is: master_mode.py badge. Keep what I already have.
```

[Session Board](https://github.com/chinmayraj28/session-board), my other plugin, shows the same phase in a side panel with no setup.

## What it costs, and what it touches

- **It uses more of your Claude usage than a normal session.** Several subagents work at once, and some run on Opus. For a small job it is meant to say so and just do the job. Do not use it for one-file fixes.
- **It sends nothing anywhere itself.** The scripts make no network requests.
- **Four hooks run on your computer.** They run when you send a prompt, when Claude starts a skill, and when a session starts or ends. They ignore everything except master mode.
- **Files it writes in your Claude config folder:** the ledger in `plans/`, and one small state file per session in `.master-sessions/`, deleted when the session ends. The queue keeps empty lock files in `~/.cache/claude-master/`.
- **Two commands run without asking you:** setting the phase and reading the free memory. Everything else follows your usual permissions.

The steps are instructions that Claude follows, not a lock. Read the plan before you say go, and read the diff before you merge.

## Update or remove

```
claude plugin update master@chinmay-master
claude plugin uninstall master@chinmay-master
```

## Develop

```
git clone https://github.com/chinmayraj28/master-mode
cd master-mode
claude --plugin-dir .                  # try it in a session
python3 -m unittest discover tests     # run the tests
claude plugin validate --strict .
```

| File | What it does |
| --- | --- |
| `skills/master/SKILL.md` | The instructions Claude follows |
| `skills/master/scripts/master_mode.py` | The hooks, the phase and the badge |
| `skills/master/scripts/heavy.py` | The memory queue |

Bug reports and ideas are welcome in [Issues](https://github.com/chinmayraj28/master-mode/issues).

## Licence

[MIT](LICENSE) © 2026 Chinmay Raj Nataraj
