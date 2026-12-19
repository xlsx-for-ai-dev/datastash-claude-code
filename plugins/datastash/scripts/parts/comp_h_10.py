def _last_wake(agent):
    v = load_state(agent).get("last_wake")
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


# The start time of each listener's Claude Code process, taken when it starts: with no time limit, a parent pid that a
# new process reuses (Claude Code killed, its pid handed on) must never keep a listener and its lock alive.
_PARENT_START = {}


def _parent_alive(pid):
    """The listener's Claude Code process still runs: the pid is alive and is still the same process."""
    if not _alive(pid):
        return False
    want = _PARENT_START.get(pid)
    if want is None:
        # P2 add (EPM LOW): the start time was unreadable when the listener started: take the first one readable now, so
        # from then on a reused pid never keeps the listener alive. Never readable: the pid alone decides.
        _PARENT_START[pid] = _proc_start(pid)
        return True
    return _proc_start(pid) == want


def _sleep(seconds, parent):
    end = time.time() + seconds
    while time.time() < end:
        if parent is not None and not _parent_alive(parent):
            return
        time.sleep(min(5, max(0.1, end - time.time())))


def cmd_end(_args):
    """SessionEnd: stop this session's listener."""
    inp = hook_input()
    me = this_session(inp)
    was_main = is_main_session(me)  # XLI-625: before the dds main mark (which makes a session main) is ended
    end_main_mark(me["sid"])
    if was_main:
        _drop(_main_path(me["sid"]))  # main lasts for the session's lifetime only
        _drop(state_path(f"{PERSON_SLUG}-{me['sid']}"))
    if me["sid"]:
        _drop(_request_path(me["sid"]))
        if re.fullmatch(SID_RE, str(me["sid"])):
            _drop(os.path.join(STATE, f"new-session-told-{me['sid']}"))  # XLI-435: told once; the session ended
            _drop(_run_version_path(me["sid"]))  # XLI-506: the version this session switched to ends with it
            _drop(_blocked_prompt_path(me["sid"]))  # XLI-508 (S25): the blocked prompt's hash ends with its session
        _drop(_seen_path(me["sid"]))
        _drop(os.path.join(STATE, f"setup-checked-sid-{me['sid']}"))
        try:  # XLI-519: when the person was last here, kept past the session's end for a resume's away-gap rule
            welcome_seen_keep(me["sid"])
        except Exception:  # noqa: BLE001  never in the session end's way
            pass
        for part in ("", ".tools", ".asked", ".tests", ".work", WELCOME_STAMP):
            _drop(os.path.join(STATE, f"turn-{me['sid']}{part}"))
        for p in (_view_path(me["sid"]), _prompts_path(me["sid"]), _typed_used_path(me["sid"]), _outcome_path(me["sid"])):
            _drop(p)
    try:  # XLI-1172a: this session's helper rows that never stopped end as "gone" (a background run; never in the way)
        helpers_gone(inp)
    except Exception:  # noqa: BLE001
        pass
    stop_session_listeners(str(inp.get("session_id") or ""), _session_pid())
    return 0


def stop_session_listeners(sid, parent=None):
    """XLI-374: stop every listener this session started, found by its session id in the lock files (never by resolving
    the folder's agent again, which may have changed since it started: a parked or fallback listener is found too).
    XLI-1013 D4: with parent (the ending Claude Code process), a record naming another process is left alone."""
    if not sid:
        return []
    try:
        names = sorted(os.listdir(STATE))
    except OSError:
        return []
    stopped = []
    for n in names:
        if not re.fullmatch(r"agent-.+\.listener\.lock", n):
            continue
        info = read_json(os.path.join(STATE, n), {})
        pid = info.get("pid")
        rp = info.get("parent")
        if (parent is not None and isinstance(rp, int) and not isinstance(rp, bool) and rp > 1
                and (rp != parent or (info.get("parent_start") is not None
                                      and info.get("parent_start") != _proc_start(parent)))):
            continue
        if (isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 and info.get("session_id") == sid
                and _lock_held(os.path.join(STATE, n))
                and (info.get("start") is None or _proc_start(pid) == info.get("start"))
                and _is_listener(pid)):
            try:
                os.kill(pid, signal.SIGTERM)
                stopped.append(pid)
            except OSError:
                pass
    return stopped


def _lock_held(path):
    """P2 add (EPM LOW, pid reuse): True when some process holds this listener lock now (a lock nobody holds names a
    listener that ended, whose pid may be another process by now). Where there are no file locks, True (the other
    checks decide)."""
    if fcntl is None:
        return True
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def _is_listener(pid):
    """True when pid runs this very script with the listen or watch subcommand (exact argv match)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
    except OSError:
        try:
            out = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True,
                                 timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        argv = out.split()
    if not argv or argv[-1] not in ("listen", "watch"):
        return False
    me = os.path.realpath(__file__)
    return any(os.path.realpath(a) == me or _plugin_script(a) for a in argv[:-1] if "datastash" in a)


# XLI-704 (12-06): one listener per agent per session. The hooks start `datastash listen` at the session start, at every
# Stop and at each idle notice, so a session starts many; only one may run. A start that finds its own session's listener
# exits at once, and each start stops the session's older listen children that hold no lock (old copies' waiters, a
# waiter a newer start replaces). Only a direct child of the same Claude Code process with this script's `listen` argv,
# at least EXTRAS_MIN_AGE_SECONDS older than the start, holding no listener or standby lock, is ever stopped.
EXTRAS_MIN_AGE_SECONDS = 60
_LOCK_FILE_RE = r"agent-.+\.listener\.lock"


def _own_session_listens(s, sid, parent):
    """True when agent s's listener lock record is this session's: its session id, or its Claude Code process (same pid
    and start time). An empty record (a lock just taken, not yet written) is read again a few times first."""
    rec = read_json(lock_path(s), {})
    for _ in range(5):
        if rec:
            break
        time.sleep(0.2)
        rec = read_json(lock_path(s), {})
    if _same_session_holder(rec, sid, parent):
        return True
    p = rec.get("parent")
    return (parent is not None and isinstance(p, int) and not isinstance(p, bool) and p == parent
            and rec.get("parent_start") is not None and rec.get("parent_start") == _proc_start(parent))


def _same_session_holder(rec, sid, parent):
    """XLI-1013 D1: this lock record is this very session's listener. A record that names a holder process is ours only
    when that is our Claude Code process (an unreadable start time does not count against it); a record without one
    (an older copy's) falls back to the session id."""
    p = rec.get("parent")
    if isinstance(p, int) and not isinstance(p, bool) and p > 1:
        if parent is None or p != parent:
            return False
        want, have = rec.get("parent_start"), _proc_start(parent)
        return want is None or have is None or want == have
    return bool(sid) and rec.get("session_id") == sid


def _session_holds_lock(sid, parent=None):
    """True when some listener lock held now names session sid (and, with parent, is that Claude Code process's)."""
    if not sid:
        return False
    try:
        names = os.listdir(STATE)
    except OSError:
        return False
    for n in names:
        path = os.path.join(STATE, n)
        if re.fullmatch(_LOCK_FILE_RE, n) and _lock_held(path):
            rec = read_json(path, {})
            if rec.get("session_id") == sid and (parent is None or _same_session_holder(rec, sid, parent)):
                return True
    return False


def _held_lock_pids():
    """The pids holding a listener (or standby) lock now; None when any held lock's record is empty or unreadable."""
    try:
        names = os.listdir(STATE)
    except FileNotFoundError:
        return set()  # no state folder yet: no lock is held
    except OSError:
        return None
    pids = set()
    for n in names:
        path = os.path.join(STATE, n)
        if not re.fullmatch(_LOCK_FILE_RE, n) or not _lock_held(path):
            continue
        pid = read_json(path, {}).get("pid")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
            return None
        pids.add(pid)
    return pids


def _child_pids(parent):
    """parent's direct children (pgrep -P, else ps -A); None when neither answers."""
    try:
        r = subprocess.run(["pgrep", "-P", str(parent)], capture_output=True, text=True, timeout=5)
        if r.returncode in (0, 1):  # 1: no children
            return {int(x) for x in r.stdout.split()}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        r = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            return None
        return {int(a[0]) for a in (line.split() for line in r.stdout.splitlines()) if len(a) == 2 and a[1] == str(parent)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _stat_fields(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            st = f.read()
        return st[st.rindex(")") + 2:].split()
    except (OSError, ValueError):
        return None


def _ppid_of(pid):
    f = _stat_fields(pid)
    try:
        if f is not None:
            return int(f[1])
        return int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True,
                                  timeout=3).stdout.strip())
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _age_seconds(pid):
    """How long pid has run, in seconds (a number, so ages can be compared), or None."""
    f = _stat_fields(pid)
    if f is not None:
        try:
            with open("/proc/uptime") as u:
                up = float(u.read().split()[0])
            return up - int(f[19]) / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError):
            return None
    try:
        t = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", t)
    if not m:
        return None
    d, h, mi, sec = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi) * 60 + int(sec)


def _is_listen_run(pid):
    """True when pid runs a datastash plugin copy's `listen` (never the watch)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            last = [a for a in f.read().split(b"\0") if a][-1:]
        last = [a.decode("utf-8", "replace") for a in last]
    except OSError:
        try:
            last = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True,
                                  timeout=3).stdout.split()[-1:]
        except (OSError, subprocess.SubprocessError):
            return False
    return last == ["listen"] and _is_listener(pid)


def _stop_session_extras(parent):
    """Stop this session's older lock-less listen children (see EXTRAS_MIN_AGE_SECONDS); returns how many. Only a
    start that is itself a listen child of parent (as the hooks start it) stops its siblings. Any doubt (an unknown age,
    child list or lock record) stops nothing."""
    if parent is None or parent <= 1 or fcntl is None:
        return 0
    try:
        me = os.getpid()
        if os.getppid() != parent or not _is_listen_run(me):
            return 0
        my_age = _age_seconds(me)
        held = _held_lock_pids()
        kids = _child_pids(parent) if my_age is not None and held is not None else None
        if not kids:
            return 0
        cands = {}
        for pid in kids:
            if pid == me or pid in held or _ppid_of(pid) != parent or not _is_listen_run(pid):
                continue
            age = _age_seconds(pid)
            start = _proc_start(pid)
            if age is None or start is None or age - my_age < EXTRAS_MIN_AGE_SECONDS:
                continue
            cands[pid] = start
        if not cands:
            return 0
        time.sleep(1)  # a second look: a listener that just woke its session closes its lock before it exits
        held = _held_lock_pids()
        if held is None:
            return 0
        n = 0
        for pid, start in cands.items():
            if pid in held or not _alive(pid) or _proc_start(pid) != start or _ppid_of(pid) != parent:
                continue
            try:
                os.kill(pid, signal.SIGTERM)
                n += 1
            except OSError:
                pass
        if n:
            log("listen", f"listen: stopped {n} older listener(s) of this session")
        return n
    except Exception:  # noqa: BLE001  never in the listener's way
        return 0


def _plugin_script(path):
    """XLI-435 #5: True when path is the helper of a datastash plugin copy (any version: a session may still run an older
    copy's listener): <plugin>/scripts/datastash or scripts/cli/datastash, with that copy's .claude-plugin/plugin.json
    named datastash."""
    try:
        rp = os.path.realpath(path)
        if rp in fixed_command_files():
            return True  # XLI-545: the fixed launcher runs a plugin copy's helper
        d = os.path.dirname(rp)
        if os.path.basename(d) == "cli":  # the PATH command (scripts/cli/datastash) runs the same helper
            d = os.path.dirname(d)
        if os.path.basename(rp) != "datastash" or os.path.basename(d) != "scripts":
            return False
        meta = read_json(os.path.join(os.path.dirname(d), ".claude-plugin", "plugin.json"), {})
        return isinstance(meta, dict) and meta.get("name") == "datastash" and os.path.isfile(rp)
    except (OSError, ValueError):
        return False


def listener_running(s):
    """XLI-435 #5: (running?, lock info) for agent s's listener, the one check status, doctor and the self-check share:
    the lock names a live process that still holds it, started when the lock says, running a datastash listener."""
    p = lock_path(s)
    info = read_json(p, {})
    info = info if isinstance(info, dict) else {}
    pid = info.get("pid")
    ok = (isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 and _alive(pid) and _lock_held(p)
          and (info.get("start") is None or _proc_start(pid) == info.get("start")) and _is_listener(pid))
    return ok, info
