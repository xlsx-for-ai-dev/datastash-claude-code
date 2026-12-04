#!/usr/bin/env python3
"""e2e_fresh.py CMD [ARGS...]: run CMD the way a fresh person's terminal would, with no Claude Code process above it.

The e2e scripts call the plugin's datastash command straight from the test's own shell. When the e2e itself runs
under an agent's Claude Code (a release run, a builder), that outer Claude Code is a process above every such call, and
the plugin finds the session it works for by walking the process tree (_claude_chain), not by env. env -i clears the
outer session's env (CLAUDE_CODE_SESSION_ID and the rest) but not the process tree, so the outer session, which has no
start record in the throwaway HOME, got pinned to the folder of its first call (XLI-669, 1.0.115 release run 2).

Here CMD runs in a new session, under a process that has been reparented away from the test's shell (double fork), so
nothing above it is the outer Claude Code: exactly a person's own terminal. stdin, stdout and stderr pass through and
CMD's exit status is kept. If a Claude Code process is still above CMD after the detach, nothing runs: exit 2, CAN'T RUN.
"""
import os
import subprocess
import sys
import time


def _claude_above():
    """True when a process above this one is Claude Code (the plugin's own test: "claude" in the command's name)."""
    pid = os.getppid()
    for _ in range(64):
        if pid <= 1:
            return False
        try:
            out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True,
                                 timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return True
        parts = out.split(None, 1)
        if not parts:
            return False
        if len(parts) > 1 and "claude" in os.path.basename(parts[1]).lower():
            return True
        try:
            pid = int(parts[0])
        except ValueError:
            return True
    return True


def main(argv):
    if not argv:
        sys.stderr.write("usage: e2e_fresh.py CMD [ARGS...]\n")
        return 2
    r, w = os.pipe()
    mid = os.fork()
    if mid == 0:
        os.close(r)
        if os.fork() != 0:
            os._exit(0)
        end = time.time() + 10
        while os.getppid() == mid and time.time() < end:  # wait until the middle process is gone: reparented
            time.sleep(0.01)
        os.setsid()
        if os.getppid() == mid or _claude_above():
            sys.stderr.write("CAN'T RUN: a Claude Code process is still above the e2e call after the detach\n")
            rc = 2
        else:
            try:
                rc = subprocess.run(argv).returncode
            except OSError as e:
                sys.stderr.write(f"e2e_fresh: {e}\n")
                rc = 127
        os.write(w, str(rc if rc >= 0 else 128 - rc).encode())
        os._exit(0)
    os.close(w)
    os.waitpid(mid, 0)
    data = b""
    while True:
        chunk = os.read(r, 64)
        if not chunk:
            break
        data += chunk
    os.close(r)
    return int(data) if data.strip().isdigit() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
