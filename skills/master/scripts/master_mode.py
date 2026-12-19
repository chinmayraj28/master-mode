#!/usr/bin/env python3
"""master_mode.py: state, hooks and status-line badge for the /master skill.

State lives in one small JSON file per Claude Code session:
    $CLAUDE_CONFIG_DIR/.master-sessions/<session_id>.json   (falls back to ~/.claude)

Hook entry points (read the hook's JSON from stdin):
    hook-prompt   UserPromptSubmit: "/master ..." turns master mode on; "/master off" and
                  "/master status" are answered here and never reach the model.
    hook-skill    PreToolUse (matcher "Skill"): the model started the master skill itself.
    hook-start    SessionStart: after a compaction, resume or clear, remind the model that
                  master mode is on and where its ledger is.
    hook-end      SessionEnd: delete this session's state file.

Commands the orchestrator runs from Bash (the session id defaults to $CLAUDE_CODE_SESSION_ID):
    set [key=value ...]   keys: phase, progress, feature, ledger
    off                   turn master mode off
    status                print the current state

Status line:
    badge         reads the status-line JSON from stdin and prints "[MASTER]" or
                  "[MASTER:BUILD 2/5]" when this session is in master mode, nothing otherwise.

Every hook exits 0 and prints nothing on bad input, so a bug here can never block a prompt.
"""

import json
import os
import re
import shlex
import sys
import time

CONFIG_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
STATE_DIR = os.path.join(CONFIG_DIR, ".master-sessions")
SELF = os.path.abspath(__file__)
SKILL = os.path.join(os.path.dirname(os.path.dirname(SELF)), "SKILL.md")

SID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
PHASES = ("understand", "plan", "await", "split", "build", "verify", "fix", "report", "done", "blocked")
PROGRESS_RE = re.compile(r"^\d{1,3}/\d{1,3}$")
# "/master", "/master <args>", and the plugin-qualified form "/master:master <args>".
CMD_RE = re.compile(r"^/master(?::master)?(?:\s+(.*))?$", re.S)

PURPLE = "\033[38;5;141m"
YELLOW = "\033[38;5;220m"
RED = "\033[38;5;203m"
GREEN = "\033[38;5;114m"
RESET = "\033[0m"


# ---------- state file helpers ----------

def _path(sid):
    if not sid or not SID_RE.match(sid):
        return None
    return os.path.join(STATE_DIR, sid + ".json")


def load(sid):
    p = _path(sid)
    if not p or os.path.islink(p) or not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.loads(f.read(8192))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save(sid, state):
    p = _path(sid)
    if not p:
        return False
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    if os.path.islink(p):
        os.unlink(p)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)  # atomic: the status line never reads a half-written file
    return True


def remove(sid):
    p = _path(sid)
    if p and os.path.lexists(p):
        os.unlink(p)
        return True
    return False


def clean_text(value, limit):
    """Drop control characters (no terminal escapes) and cap the length."""
    return re.sub(r"[\x00-\x1f\x7f]", "", str(value))[:limit]


def read_stdin_json():
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def activate(sid, feature):
    state = load(sid) or {}
    state.setdefault("started", int(time.time()))
    state.setdefault("phase", "understand")
    state.setdefault("progress", "")
    state.setdefault("ledger", "")
    if feature:
        state["feature"] = clean_text(feature, 200)
    state.setdefault("feature", "")
    save(sid, state)
    return state


def context_note(sid, state, reason):
    ledger = state.get("ledger") or "(not created yet)"
    return (
        f"MASTER MODE ON ({reason}). Session id: {sid}. Current phase: {state.get('phase')}"
        f"{' ' + state['progress'] if state.get('progress') else ''}. Ledger: {ledger}.\n"
        f"Keep the status badge in sync at every phase change with: "
        f"python3 -I {shlex.quote(SELF)} set phase=<{'|'.join(PHASES)}> [progress=N/M] [ledger=<path>] [feature=<short name>]\n"
        f"Follow the master skill; if its steps are no longer in the conversation, read {SKILL} again."
    )


def emit(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))


def describe(state):
    if not state:
        return "Master mode is off for this session."
    lines = ["Master mode is ON for this session."]
    if state.get("feature"):
        lines.append(f"Feature: {state['feature']}")
    phase = state.get("phase") or "understand"
    lines.append(f"Phase: {phase}{' ' + state['progress'] if state.get('progress') else ''}")
    if state.get("ledger"):
        lines.append(f"Ledger: {state['ledger']}")
    if state.get("started"):
        mins = max(0, int((time.time() - state["started"]) / 60))
        lines.append(f"Running for: {mins} min")
    return "\n".join(lines)


# ---------- hooks ----------

def hook_prompt():
    data = read_stdin_json()
    sid = data.get("session_id", "")
    prompt = (data.get("prompt") or "").strip()
    m = CMD_RE.match(prompt)
    if not m or not _path(sid):
        return
    arg = (m.group(1) or "").strip()
    word = arg.lower()
    # off/status are not blocked: a blocked prompt shows as "operation blocked by hook",
    # leaves the text in the input box, and adds no message, so the status line would not
    # refresh. Instead the hook does the work now and tells the model to reply in one line.
    if word in ("off", "stop", "end", "exit"):
        removed = remove(sid)
        result = "Master mode off." if removed else "Master mode was already off."
        emit("UserPromptSubmit",
             f"MASTER CONTROL: the user typed /master {word}. The hook has already handled it: {result} "
             f"The status badge clears as soon as you reply. Reply with exactly '{result}' and nothing else. "
             f"Do not run any tools and ignore the master skill's steps for this message.")
        return
    if word == "status":
        emit("UserPromptSubmit",
             "MASTER CONTROL: the user typed /master status. Current state:\n" + describe(load(sid)) +
             "\nRelay this state to the user in two or three plain sentences. "
             "Do not run any tools and ignore the master skill's steps for this message.")
        return
    state = activate(sid, "" if word == "resume" else arg)
    emit("UserPromptSubmit", context_note(sid, state, "resume requested" if word == "resume" else "/master typed"))


def hook_skill():
    data = read_stdin_json()
    sid = data.get("session_id", "")
    tool_input = data.get("tool_input") or {}
    skill = str(tool_input.get("skill", "")).strip().lstrip("/")
    if skill not in ("master", "master:master") or not _path(sid):
        return
    args = str(tool_input.get("args", "") or "").strip()
    if args.lower() in ("off", "stop", "end", "exit"):
        remove(sid)
        return
    state = activate(sid, args)
    emit("PreToolUse", context_note(sid, state, "skill invoked"))


def hook_start():
    data = read_stdin_json()
    sid = data.get("session_id", "")
    state = load(sid)
    if not state:
        return
    emit("SessionStart", context_note(sid, state, f"session {data.get('source', 'restarted')}")
         + "\nRe-read the ledger before doing anything else; it is the source of truth after a compaction.")


def hook_end():
    data = read_stdin_json()
    remove(data.get("session_id", ""))
    # Sweep state left behind by sessions that crashed without a SessionEnd (older than 7 days).
    try:
        cutoff = time.time() - 7 * 86400
        for name in os.listdir(STATE_DIR):
            p = os.path.join(STATE_DIR, name)
            if name.endswith(".json") and os.path.getmtime(p) < cutoff:
                os.unlink(p)
    except OSError:
        pass


# ---------- CLI for the orchestrator ----------

def cmd_set(args):
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    updates = {}
    for a in args:
        if a.startswith("sid="):
            sid = a[4:]
            continue
        if "=" not in a:
            sys.exit(f"bad argument {a!r}; expected key=value")
        k, v = a.split("=", 1)
        if k == "phase":
            v = v.lower()
            if v not in PHASES:
                sys.exit(f"unknown phase {v!r}; use one of {', '.join(PHASES)}")
        elif k == "progress":
            if v and not PROGRESS_RE.match(v):
                sys.exit("progress must look like 2/5 (or be empty)")
        elif k == "ledger":
            v = os.path.abspath(os.path.expanduser(v)) if v else ""
        elif k == "feature":
            v = clean_text(v, 200)
        else:
            sys.exit(f"unknown key {k!r}; use phase, progress, ledger or feature")
        updates[k] = v
    if not _path(sid):
        sys.exit("no valid session id (CLAUDE_CODE_SESSION_ID unset); pass sid=<id>")
    state = load(sid) or activate(sid, "")
    if "phase" in updates and "progress" not in updates and updates["phase"] != state.get("phase"):
        updates["progress"] = ""  # a new phase starts with no counter unless one is given
    state.update(updates)
    save(sid, state)
    print(describe(state))


def cmd_off(args):
    sid = args[0] if args else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    print("Master mode off." if remove(sid) else "Master mode was not on.")


def cmd_status(args):
    sid = args[0] if args else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    print(describe(load(sid)))


def badge():
    data = read_stdin_json()
    state = load(data.get("session_id", ""))
    if not state:
        return
    phase = str(state.get("phase") or "")
    if phase not in PHASES:
        phase = ""
    progress = str(state.get("progress") or "")
    if not PROGRESS_RE.match(progress):
        progress = ""
    color = {"await": YELLOW, "blocked": RED, "done": GREEN}.get(phase, PURPLE)
    label = "MASTER"
    if phase:
        label += ":" + phase.upper() + (" " + progress if progress else "")
    sys.stdout.write(f"{color}[{label}]{RESET}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, rest = sys.argv[1], sys.argv[2:]
    hooks = {"hook-prompt": hook_prompt, "hook-skill": hook_skill,
             "hook-start": hook_start, "hook-end": hook_end, "badge": badge}
    if cmd in hooks:
        try:
            hooks[cmd]()
        except Exception:
            pass  # never break the user's prompt or status line
        return
    {"set": cmd_set, "off": cmd_off, "status": cmd_status}.get(
        cmd, lambda _a: sys.exit(f"unknown command {cmd!r}"))(rest)


if __name__ == "__main__":
    main()
