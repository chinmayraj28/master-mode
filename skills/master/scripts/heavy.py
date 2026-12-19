#!/usr/bin/env python3
"""heavy.py: run memory-hungry commands (type checks, tests, builds) without filling the memory.

    heavy.py <command> [args...]   wait until there is room, then run the command
    heavy.py --status              say how much memory is free and how many builders are safe

Every session on the computer shares one queue. The rules scale with the computer's size:

    reserve   15% of all memory is never handed out
    need      what one heavy command may use: 3 GB, or less on a computer under 16 GB
    first     the first command runs when the reserve is free
    next      one more runs beside N others only when there is room for N + 1 of them

If memory stays below the reserve, nothing runs and the exit code is 75, so a skipped check is
never mistaken for a passed one. If free memory cannot be read, commands run one at a time.

Settings (environment variables):
    HEAVY_MAX        most commands at once (default: half the CPU cores, 1 to 8)
    HEAVY_LOW_WAIT   seconds to wait when memory is below the reserve (default 90)
    HEAVY_LOCK_DIR   where the queue lives (default ~/.cache/claude-master)
"""

import os
import re
import signal
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

NOT_RUN = 75
RESERVE = 0.15
NEED_MB = 3072
NEED_SHARE = 3 / 16
POLL_SECONDS = 2


# ---------- memory ----------

def _mac_memory():
    total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout)
    out = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True, timeout=5).stdout
    percent = int(re.search(r"free percentage:\s*(\d+)%", out).group(1))
    total_mb = total / 1048576
    return total_mb * percent / 100, total_mb


def _linux_memory():
    with open("/proc/meminfo", encoding="ascii") as f:
        kb = {line.split(":")[0]: int(line.split()[1]) for line in f if len(line.split()) > 1}
    return kb["MemAvailable"] / 1024, kb["MemTotal"] / 1024


def memory():
    """(free MB, total MB), or None when this computer does not say."""
    fake = os.environ.get("HEAVY_FAKE_MEMORY")  # for the tests: "free/total" in MB, or a file holding that
    try:
        if fake is not None:
            if os.path.isfile(fake):
                with open(fake, encoding="ascii") as f:
                    fake = f.read()
            free, total = fake.split("/")
            return float(free), float(total)
        return _mac_memory() if sys.platform == "darwin" else _linux_memory()
    except (OSError, ValueError, KeyError, AttributeError, subprocess.SubprocessError):
        return None


def need(total):
    return min(NEED_MB, total * NEED_SHARE)


def may_start(mem, running):
    if mem is None:
        return running == 0
    free, total = mem
    room = free - total * RESERVE
    return room >= 0 if running == 0 else room >= need(total) * (running + 1)


def is_low(mem):
    return mem is not None and mem[0] < mem[1] * RESERVE


def status(mem):
    if mem is None:
        return "UNKNOWN: free memory cannot be read here. Run at most 2 builders."
    free, total = mem
    room = free - total * RESERVE
    said = f"{free / 1024:.1f} GB of {total / 1024:.1f} GB free"
    if room < need(total):
        return f"LOW: {said}. Start nothing new."
    if room < 2 * need(total):
        return f"TIGHT: {said}. Run at most 2 builders."
    return f"OK: {said}. Run at most 4 builders."


# ---------- queue ----------

def number(name, default, least):
    try:
        return max(least, int(os.environ[name]))
    except (KeyError, ValueError):
        return default


def lock_dir():
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    path = os.environ.get("HEAVY_LOCK_DIR") or os.path.join(cache, "claude-master")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def take(path):
    """An open, locked file, or None when somebody else holds it. The system frees it if we die."""
    f = open(path, "a", encoding="ascii")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def try_slot(folder, most, mem):
    """One look at the queue, alone, so that two commands never both take the last room."""
    with open(os.path.join(folder, "gate"), "a", encoding="ascii") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        slots = [take(os.path.join(folder, f"slot.{i}")) for i in range(most)]
        idle = [s for s in slots if s is not None]
        mine = idle.pop() if idle and may_start(mem, most - len(idle)) else None
        for s in idle:
            s.close()
        return mine


def say(text):
    print(f"heavy: {text}", file=sys.stderr, flush=True)


def wait_for_slot(shown):
    folder, most = lock_dir(), number("HEAVY_MAX", max(1, min(8, (os.cpu_count() or 2) // 2)), 1)
    patience = number("HEAVY_LOW_WAIT", 90, 0)
    low_since, told = None, False
    while True:
        mem = memory()
        if is_low(mem):
            low_since = low_since or time.monotonic()
            if time.monotonic() - low_since >= patience:
                say(f"memory stayed too low for {patience} s, so this did NOT run: {shown}")
                return None
        else:
            low_since = None
            slot = try_slot(folder, most, mem)
            if slot is not None:
                return slot
        if not told:
            say(f"waiting for {'memory' if low_since else 'other heavy commands'} before running: {shown}")
            told = True
        time.sleep(POLL_SECONDS)


def run(command):
    try:
        child = subprocess.Popen(command)
    except OSError as error:
        say(f"cannot run {command[0]}: {error.strerror}")
        return 127 if isinstance(error, FileNotFoundError) else 126
    # Ctrl+C reaches the child by itself; a stop sent to us alone has to be passed on.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda number, _frame: child.send_signal(number))
    code = child.wait()
    return code if code >= 0 else 128 - code


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    if argv[0] == "--status":
        print(status(memory()))
        return 0
    if fcntl is None:
        say("no queue on this system, running straight away")
        return run(argv)
    slot = wait_for_slot(" ".join(argv))
    if slot is None:
        return NOT_RUN
    with slot:
        return run(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
