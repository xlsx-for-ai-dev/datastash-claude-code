# Claude Code keeps a running session on the plugin copy it started with: every hook command names that copy's versioned
# cache folder (${CLAUDE_PLUGIN_ROOT}), and an old folder stays while a session uses it. So the copy a session loaded is
# the launcher: between turns (a real session start or the person's prompt; a Stop that ends the turn records it for the
# next turn; never mid-turn, so never at the SessionStart of an auto-compaction) it looks at
# Claude Code's own installed_plugins.json, and when the copy a new session in this folder would load is newer (one
# Claude Code installed, so the reviewed and pinned release self-update brought; a usable copy in the same cache folder),
# it records that version for this session and runs it in its place (exec, same process, same input). Every hook of the
# session (tool hooks and subagent stops mid-turn too) and the datastash command then follow that record, so a turn
# never changes version half-way, and the background listener restarts itself on it between two polls. No person step,
# no restart. The person's "turn off self-update" holds: no new switch while it is off. What a hook can't change: the
# hook list itself, skill text, slash commands, subagents and the connector setup are read by Claude Code at the session
# start (or /reload-plugins). When the new copy changes one of those, the session is told once, and the morning update
# lists the sessions that still need /reload-plugins (an agent on its own restarts at its next seam) until done.
SWITCH_BOUNDARY = ("check", "prompt", "status-check")  # a real SessionStart, UserPromptSubmit, a Stop that ends the turn
SWITCH_FOLLOW = ("listen", "end", "agent-tool")  # the other hook entry points (and time-per-card hook, self-update)
RELOAD_PARTS = (("hooks", os.path.join("hooks", "hooks.json"), "hook list"), ("skills", "skills", "skill text"),
                ("commands", "commands", "slash commands"), ("agents", "agents", "subagents"),
                ("connector", ".mcp.json", "connector setup"))
RELOAD_LINE = ("datastash updated to v{version} in this session, with no restart. Its new {parts} load with "
               "/reload-plugins: type /reload-plugins here (or start a new session).")
RELOAD_AI = ("datastash note (update): datastash v{version} now runs in this session with no restart, but its new {parts} "
             "load only when the person types /reload-plugins or in a new session. If you work on your own with no "
             "person here, stop at the nearest safe point now, save your results, status and memory (status line, "
             "notes, your datastash tabs), restart at once, and resume from what you saved; otherwise do nothing: "
             "the person was told.")
LISTEN_SWITCH = "switch"  # _listen_start's result when the listener should start again on the newer copy
LISTEN_RESTART = "restart"  # XLI-516: this folder's fresh agent: the listener starts again here, on it
_SWITCH_FAILED = []  # an exec that failed in this process: no second try


def _run_version_path(sid):
    return os.path.join(STATE, f"run-version-{sid}.json")


def _usable_copy(version, here):
    """The cache folder of `version` beside this copy (<plugins>/cache/datastash/datastash/<version>) when it is a whole
    copy of that version this user owns (its plugin.json says it, its script is a plain file of this user, and every part
    its parts/MANIFEST lists is a plain file of this user: parts_whole, XLI-762), else None."""
    root = os.path.join(os.path.dirname(here), version)
    try:
        if os.path.realpath(root) != root or os.path.islink(os.path.join(root, "scripts")):
            return None  # a link out of Claude Code's cache folder never runs (the folder or its scripts folder)
        st = os.lstat(os.path.join(root, "scripts", "datastash"))
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or plugin_version(root) != version:
        return None
    if not parts_whole(os.path.join(root, "scripts"), os.getuid()):
        return None
    return root


def _switch_allowed():
    here = os.path.realpath(PLUGIN_ROOT)
    if _SWITCH_FAILED or os.environ.get("DATASTASH_NO_SWITCH") == "1" or version_tuple(PLUGIN_VERSION) is None \
            or not installed_from_marketplace(here):
        return None
    return here


def switch_target(folder):
    """(version, root) of the newer copy a new session in `folder` would load, when this session may switch to it now;
    else None. Never while the person has self-update off, never for a development copy."""
    here = _switch_allowed()
    if here is None or not self_update_on():
        return None
    _plugins, entries = installed_entries(here)
    e = next((e for e in entries or [] if _entry_applies(e, folder)), None)
    if e is None or version_tuple(e["version"]) <= version_tuple(PLUGIN_VERSION):
        return None
    root = _usable_copy(e["version"], here)
    return (e["version"], root) if root else None


def read_run_version(sid):
    rec = read_json(_run_version_path(sid), None) if sid and re.fullmatch(SID_RE, str(sid)) else None
    return rec if isinstance(rec, dict) and version_tuple(rec.get("version")) else None


def follow_target(sid):
    """(version, root) this session's record names, when it is newer than this copy and still usable; else None."""
    here = _switch_allowed()
    rec = read_run_version(sid) if here else None
    if rec is None or version_tuple(rec["version"]) <= version_tuple(PLUGIN_VERSION):
        return None
    root = _usable_copy(rec["version"], here)
    return (rec["version"], root) if root else None


def _part_digest(root, rel):
    """What Claude Code reads of one part at a session start: the hooks of hooks.json (its description text is not a
    hook), or every file of a folder or the file itself, by path and bytes; None when it is not there."""
    p = os.path.join(root, rel)
    if rel.endswith("hooks.json"):
        d = read_json(p, None)
        return json.dumps(d.get("hooks"), sort_keys=True) if isinstance(d, dict) else None
    h = hashlib.sha256()
    if os.path.isfile(p):
        with open(p, "rb") as f:
            h.update(f.read())
        return h.hexdigest()
    if not os.path.isdir(p):
        return None
    for d, dirs, names in os.walk(p):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for n in sorted(names):
            q = os.path.join(d, n)
            h.update(os.path.relpath(q, p).encode() + b"\0")
            try:
                with open(q, "rb") as f:
                    h.update(hashlib.sha256(f.read()).digest())
            except OSError:
                h.update(b"?")
    return h.hexdigest()


def reload_parts(old_root, new_root):
    """The parts (names of RELOAD_PARTS) that differ between the copy the session loaded and the newer one."""
    out = []
    for name, rel, _say in RELOAD_PARTS:
        try:
            if _part_digest(old_root, rel) != _part_digest(new_root, rel):
                out.append(name)
        except (OSError, ValueError):
            out.append(name)
    return out


def _parts_text(parts):
    says = [say for name, _rel, say in RELOAD_PARTS if name in (parts or [])]
    return says[0] if len(says) == 1 else ", ".join(says[:-1]) + " and " + says[-1] if says else ""


def boundary_switch(sid, inp):
    """Between turns, in the copy the session loaded: the version this session runs from now on, recorded; (version,
    root) to run instead of this copy, or None. A session whose own hooks run the recorded version (a /reload-plugins, a
    new session) drops the record."""
    if not sid or not re.fullmatch(SID_RE, str(sid)) or os.environ.get("DATASTASH_LOADED_ROOT"):
        return None
    folder = session_here(inp)
    rec = read_run_version(sid)
    t = switch_target(folder)
    if t is None:
        if rec is not None and version_tuple(rec["version"]) <= version_tuple(PLUGIN_VERSION):
            _drop(_run_version_path(sid))  # this session's hooks run that version themselves now: nothing to reload
            return None
        return follow_target(sid)  # switched before self-update was turned off: never back mid-session
    return t if _record_switch(sid, inp, t, os.path.realpath(PLUGIN_ROOT), rec, folder) else None


def _record_switch(sid, inp, t, here, rec, folder):
    """Writes this session's record: it runs t's version from now on; `here` is the copy Claude Code loaded for it.
    True when the record says so (written now or already)."""
    version, root = t
    parts = reload_parts(here, root)
    same = rec is not None and rec.get("version") == version
    if same and rec.get("reload") == parts and rec.get("loaded_root") == here:
        return True
    proc = this_session(inp)["proc"]
    new = {"version": version, "from": plugin_version(here) or PLUGIN_VERSION, "loaded_root": here, "reload": parts,
           "at": rec.get("at") if same else int(time.time()), "told": bool(same and rec.get("told") and rec.get("reload") == parts),
           "project": folder, "pid": proc[0] if proc else None, "start": proc[1] if proc else None}
    try:
        ensure_dirs()
        write_private(_run_version_path(sid), json.dumps(new))
        log("status", f"update: session {str(sid)[:8]} runs datastash {version} from now on (loaded {new['from']})")
    except OSError:
        return False  # not recorded: stay on this copy, so the session's hooks agree with each other
    return True


# XLI-506 review 1: a SessionStart is a turn boundary only for a real start (a new session, a resume, a /clear); the one
# after an auto-compaction comes in the middle of a turn, so it only follows the record. Unknown sources never switch.
REAL_START_SOURCES = ("startup", "resume", "clear")
_STOP_SWITCH = []  # [sid, inp]: the Stop hook records a switch only after it ended the turn (it did not block)


def _starts_a_turn(cmd, inp):
    if cmd == "check":
        return isinstance(inp, dict) and inp.get("source") in REAL_START_SOURCES
    return cmd == "prompt"


def stop_switch_after(blocked):
    """After the Stop hook ran (in whichever copy the session runs): when it did not block, the turn is over, so a newer
    copy is recorded for the next turn (no exec: this hook is done). A Stop that blocks (the turn goes on) records
    nothing; the next prompt or real turn end does. Never raises."""
    try:
        if not _STOP_SWITCH or blocked:
            return
        sid, inp = _STOP_SWITCH
        folder = session_here(inp)
        t = switch_target(folder)
        if t is not None:
            loaded = os.environ.get("DATASTASH_LOADED_ROOT") or os.path.realpath(PLUGIN_ROOT)
            _record_switch(sid, inp, t, loaded, read_run_version(sid), folder)
    except Exception as e:  # noqa: BLE001
        log("status", f"update: stop switch {type(e).__name__}")


class _StopTee:
    """sys.stdout while the Stop hook runs: written through, and kept to see whether it blocked."""

    def __init__(self, out):
        self.out, self.seen = out, []

    def write(self, text):
        self.seen.append(text)
        return self.out.write(text)

    def flush(self):
        return self.out.flush()

    def blocked(self):
        for line in "".join(self.seen).splitlines():
            try:
                if json.loads(line).get("decision") == "block":
                    return True
            except (ValueError, AttributeError):
                continue
        return False


def exec_into(root, args, raw=None):
    """Runs the newer copy's script in this process (same pid, same hook input); returns only when that failed."""
    script = os.path.join(root, "scripts", "datastash")
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=root, DATASTASH_SWITCHED_FROM=PLUGIN_VERSION or "",
               DATASTASH_LOADED_ROOT=os.environ.get("DATASTASH_LOADED_ROOT") or os.path.realpath(PLUGIN_ROOT))
    try:
        if raw is not None:
            f = tempfile.TemporaryFile()
            f.write(raw.encode("utf-8"))
            f.flush()
            f.seek(0)
            os.dup2(f.fileno(), 0)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execve(sys.executable, [sys.executable, script] + list(args), env)
    except (OSError, ValueError) as e:
        _SWITCH_FAILED.append(1)
        log("status", f"update: could not run datastash from {_tilde(root)} ({type(e).__name__}); stays on {PLUGIN_VERSION}")


def _is_hook_call(cmd, args):
    return cmd in SWITCH_BOUNDARY + SWITCH_FOLLOW and not args or (cmd, args) in (
        ("time-per-card", ["hook"]), ("self-update", []))


def switch_at_start(cmd, args, argv):
    """main(): a hook reads its input here and runs on the version its session runs (choosing it between turns); the
    datastash command follows its session's record. Returns only when this copy runs the command. Never raises."""
    try:
        if _switch_allowed() is None:
            return
        if _is_hook_call(cmd, args):
            if sys.stdin is None or sys.stdin.isatty():
                return
            raw = sys.stdin.read()
            _HOOK_RAW[0] = _HOOK_RAW[1] = raw
            try:
                inp = json.loads(raw) if raw.strip() else {}
            except ValueError:
                inp = {}
            sid = inp.get("session_id") if isinstance(inp, dict) else None
            if cmd == "status-check" and sid and re.fullmatch(SID_RE, str(sid)):
                _STOP_SWITCH[:] = [sid, inp]
            t = boundary_switch(sid, inp) if _starts_a_turn(cmd, inp) else follow_target(sid)
            if t:
                exec_into(t[1], argv, raw)
            return
        t = follow_target(os.environ.get("CLAUDE_CODE_SESSION_ID"))
        if t:
            exec_into(t[1], argv)
    except Exception as e:  # noqa: BLE001  never in the session's way: this copy runs it
        log("status", f"update: switch check {type(e).__name__}")


_LISTENER_KICK_AT = [0.0]  # when this listener last looked whether a self-update check is due


def listener_self_update_tick(s, now=None):
    """XLI-521: between two polls of a running listener (also while parked): at most once a minute it looks whether a
    self-update check is due (no check finished in the last hour on this computer; 15 minutes after a pin-mismatch) and
    starts one in the background (the same lock: never two at once). The new copy is used from the next turn, as
    always. True when it started one. Never raises."""
    try:
        now = time.time() if now is None else now
        if now - _LISTENER_KICK_AT[0] < 60:
            return False
        _LISTENER_KICK_AT[0] = now
        started = self_update_kick("listener", now=now)
        if started:
            log(s, "listen: self-update check started (none finished in the last hour)")
        return started
    except Exception:  # noqa: BLE001
        return False


def listener_switch_due(session_id):
    """The listener, between two polls: its session runs a newer copy now (it then starts again on that copy)."""
    try:
        return bool(session_id) and not _SWITCH_FAILED and follow_target(session_id) is not None
    except Exception:  # noqa: BLE001
        return False


def listener_switch(session_id, argv):
    """After the listener let go of everything: the same listen hook, on the newer copy, with its own input."""
    t = follow_target(session_id)
    if t and _HOOK_RAW[1] is not None:
        exec_into(t[1], argv, _HOOK_RAW[1])


def reload_told(sid):
    """(person line, AI note) once per session and version, when the copy this session switched to changes a part only
    /reload-plugins or a new session loads; else None."""
    rec = read_run_version(sid)
    if rec is None or rec.get("version") != PLUGIN_VERSION or not rec.get("reload") or rec.get("told"):
        return None
    rec["told"] = True
    try:
        write_private(_run_version_path(sid), json.dumps(rec))
    except OSError:
        return None  # not recorded: say nothing rather than say it at every prompt
    parts = _parts_text(rec["reload"])
    return RELOAD_LINE.format(version=PLUGIN_VERSION, parts=parts), RELOAD_AI.format(version=PLUGIN_VERSION, parts=parts)


def _live_run_records():
    """[(sid, record)] of this computer's sessions that switched and still run; records of ended sessions go."""
    out = []
    try:
        names = os.listdir(STATE)
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(r"run-version-(" + SID_RE + r")\.json", n)
        if not m:
            continue
        rec = read_run_version(m.group(1))
        pid = rec.get("pid") if rec else None
        if rec is None or not isinstance(pid, int) or not _alive(pid) or (
                rec.get("start") is not None and _proc_start(pid) != rec.get("start")):
            _drop(os.path.join(STATE, n))
            continue
        out.append((m.group(1), rec))
    return out


def _session_label(folder):
    try:
        agent, _warn = resolve(folder)
        if agent is not None and agent.get("name"):
            return disp(agent["name"])
    except (Exception, SystemExit):  # noqa: BLE001
        pass
    return os.path.basename(str(folder or "").rstrip("/")) or "a session"


def reload_report_lines():
    """The morning update's lines: per release, the sessions on this computer that still run its older skill text,
    commands, hook list or connector setup, and what to type. Nothing when no session needs it."""
    by = {}
    for _sid, rec in _live_run_records():
        if rec.get("reload"):
            v = by.setdefault(rec["version"], {"names": [], "parts": set()})
            name = _session_label(rec.get("project"))
            if name not in v["names"]:
                v["names"].append(name)
            v["parts"].update(rec["reload"])
    lines = []
    for version in sorted(by, key=version_tuple):
        names = by[version]["names"]
        where = f"{names[0]}'s session" if len(names) == 1 else "the sessions of " + ", ".join(names)
        lines.append(f"  - **datastash {version}:** runs with no restart; to load its new "
                     f"{_parts_text(sorted(by[version]['parts']))}, type **/reload-plugins** in {where} (or start a new "
                     "session there).")
    return lines


def switched_doctor_lines(sid):
    """doctor: this session runs the version it switched to (from which one, when), and what still waits for a reload."""
    rec = read_run_version(sid)
    if rec is None or rec.get("version") != PLUGIN_VERSION:
        return []
    at = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec.get("at") or time.time()))
    out = [("ok", f"update: this session runs datastash {PLUGIN_VERSION}; switched from {rec.get('from')} at {at}, with "
                  "no restart.")]
    if rec.get("reload"):
        out.append(("note", f"update: its new {_parts_text(rec['reload'])} load with /reload-plugins (typed by the person) "
                            "or in a new session."))
    return out


def self_update_now():
    """`datastash self-update --now`: the self-update pass at once (the same lock, pin and off rules; not the hour), then
    what this session gets: the new version at the end of this turn with no restart, and whether a part of it waits for
    /reload-plugins."""
    if not self_update_on():
        print(f"datastash: {SELF_UPDATE_OFF_SAY} Nothing was changed.")
        return 0
    if step_running():  # XLI-1348
        print(step_running_line())
        return 0
    res = self_update_locked(force=True, trigger="now")
    folder = session_here()
    t = switch_target(folder)
    if t is not None:
        parts = reload_parts(os.environ.get("DATASTASH_LOADED_ROOT") or os.path.realpath(PLUGIN_ROOT), t[1])
        print(f"datastash: v{t[0]} is installed. This session runs it from the end of this turn, with no restart."
              + (f" Its new {_parts_text(parts)} load with /reload-plugins (typed by the person) or in a new session."
                 if parts else ""))
        return 0
    if res in ("current", "updated", "partial", "recent", "busy", None) or not installed_from_marketplace():
        if not installed_from_marketplace():
            print(f"datastash: this copy ({PLUGIN_VERSION}) is not one Claude Code installed from the datastash "
                  "marketplace, so it does not update itself. Nothing was changed.")
        elif res == "busy":
            print("datastash: another session is updating datastash right now; this session runs the new version from "
                  "its next turn, with no restart.")
        else:
            print(f"datastash: this session runs datastash {PLUGIN_VERSION}, the newest reviewed release.")
        return 0
    why = {"pin-mismatch": "a newer release is tagged but the catalog does not pin it yet",
           "no-release": "the release list could not be read right now",
           "marketplace-failed": "Claude Code could not refresh the datastash catalog"}.get(
               res, f"the update could not finish ({_clean(res, 40)})")
    hourly, _start = self_update_next()
    print(f"datastash: {why}; nothing was changed. datastash tries again by itself from {_hm(hourly)} (15 minutes after "
          "a pin-mismatch, else an hour): at a session start, by a running listener, or at a typed prompt.")
    return 0


def cmd_self_update(args):
    """SessionStart hook (async): one self_update pass under a lock; prints nothing, always exits 0.
    XLI-429: Claude Code stops an async hook when the session ends, and a `claude -p` run ends in seconds, before the
    check is done (it stayed at "checking" and the day was used up). So the hook starts the pass on its own (a new
    session, no terminal) and returns at once; `self-update --here` runs it in this process."""
    if "--now" in (args or []):  # XLI-506: the in-session command, run by the person or the agent
        return self_update_now()
    args = list(args or [])
    trigger = args[args.index("--from") + 1] if "--from" in args[:-1] else None
    if "--here" not in args:
        # XLI-521: the SessionStart hook: a real start (a new session, a resume, a /clear) is "start" (5 minutes after
        # the last finished check); the start after a compaction comes mid-turn and keeps the hourly wait
        inp = hook_input()
        src = inp.get("source") if isinstance(inp, dict) else None
        trigger = "start" if src is None or src in REAL_START_SOURCES else "compact"
        try:
            spawn_detached([sys.executable, os.path.realpath(__file__), "self-update", "--here", "--from", trigger],
                           HOME)
            return 0
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # could not start it on its own: run it here
    else:
        hook_input()
    self_update_locked(trigger=trigger if trigger in SELF_UPDATE_TRIGGERS else "start")
    drop_junk()  # XLI-509 D6: this computer's junk agents go by themselves (at most once an hour; never the login)
    return 0


def one_copy_kick():
    """XLI-500: after /datastash:install, the self-update pass in the background (the same lock, hour, split, pin and off
    rules as at session start), so the install leaves one datastash copy. Only when there is more than one copy or no
    user copy; never fails or slows the install."""
    try:
        if self_update_on() and scopes_signature() and installed_from_marketplace():
            spawn_detached([sys.executable, os.path.realpath(__file__), "self-update", "--here", "--from", "install"],
                           HOME)
    except Exception:  # noqa: BLE001
        pass


SELF_UPDATE_LOG_RESULTS = {"updated": "installed", "partial": "installed", "current": "current", "recent": "recent",
                           "pin-mismatch": "pin-mismatch", "busy": "busy", "off": "off", "not-installed": "not-installed"}


def self_update_log_line(trigger, result, now=None):
    """XLI-521: one line in SELF_UPDATE_LOG for one check: when, what started it, this copy's version, the newest
    release known, and the result (installed, current, recent, pin-mismatch, busy, off, not-installed, else error with
    its own word). Trimmed to its newest SELF_UPDATE_LOG_KEEP lines once it passes SELF_UPDATE_LOG_MAX_BYTES. Never
    raises."""
    try:
        st = read_json(SELF_UPDATE_FILE, {})
        word = SELF_UPDATE_LOG_RESULTS.get(result) or "error"
        detail = "" if word == result else f" ({_clean(result or 'fault', 40)})"
        line = (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if now is None else now))
                + f" trigger={_clean(trigger, 20)} current={PLUGIN_VERSION or 'unknown'}"
                + f" newest={_clean(st.get('newest') or 'unknown', 20)} result={word}{detail}\n")
        ensure_dirs()
        # XLI-521 review: append and trim under the log file's own lock, and trim it in place (never a replaced file),
        # so a line another session writes at the same moment waits a few milliseconds and is never lost. Not the pass
        # lock: a "busy" line is written exactly while another pass holds that one for minutes.
        fd = os.open(SELF_UPDATE_LOG, os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "rb+", buffering=0) as f:
            if fcntl is not None:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # released when the file closes
            f.write(line.encode("utf-8", "replace"))
            if os.fstat(f.fileno()).st_size > SELF_UPDATE_LOG_MAX_BYTES:
                f.seek(0)
                keep = b"".join(f.read().splitlines(keepends=True)[-SELF_UPDATE_LOG_KEEP:])
                os.ftruncate(f.fileno(), 0)
                f.write(keep)  # O_APPEND: written from the (now empty) start
    except (OSError, ValueError, TypeError):
        pass


def self_update_kick(trigger, now=None, prompt=None):
    """XLI-521: the listener (between two polls) and the person's typed prompt start one self-update pass in the
    background when one is due for them (no check finished in the last hour; 15 minutes after a pin-mismatch). Reads
    one small file; prints nothing; never waits; True when it started one. Never while self-update is off, for a
    development copy, while an uninstall is typed, or when the state folder can't be written (each pass
    must be able to record itself, or every prompt would fetch)."""
    try:
        now = time.time() if now is None else now
        if not self_update_on() or not installed_from_marketplace() or not os.access(STATE, os.W_OK):
            return False
        if isinstance(prompt, str) and UNINSTALL_RE.fullmatch(prompt):
            return False
        if self_update_wait(read_json(SELF_UPDATE_FILE, {}), now, trigger) > 0:
            return False
        spawn_detached([sys.executable, os.path.realpath(__file__), "self-update", "--here", "--from", trigger], HOME)
        return True
    except Exception:  # noqa: BLE001  never in the session's way
        return False


def _hm(t):
    return time.strftime("%H:%M", time.localtime(t))


def self_update_next(st=None, now=None):
    """XLI-521: (when a running session's listener or typed prompt may check next, when a new session's start may):
    epoch seconds, never before now."""
    st = read_json(SELF_UPDATE_FILE, {}) if st is None else st
    now = time.time() if now is None else now
    return now + self_update_wait(st, now, "listener"), now + self_update_wait(st, now, "start")


def session_has_listener(project, me):
    """True when this session's own inbox listener runs now (the one doctor's listener line names)."""
    try:
        agent = listen_target(project, me=me) if project else None
        if agent is None:
            return False
        running, info = listener_running(agent["slug"])
        sid = (me or {}).get("sid")
        return bool(running and not (sid and info.get("session_id") and info.get("session_id") != sid))
    except Exception:  # noqa: BLE001
        return False


def self_update_when(listener, now=None, st=None):
    """XLI-521: doctor's words for exactly when this running session gets a newer release: its listener's hourly check,
    or (no listener) the person's next typed prompt after the hour; then the session runs it from its next turn."""
    now = time.time() if now is None else now
    hourly, _start = self_update_next(st, now)
    if listener:
        when = ("within a minute" if hourly <= now + 60 else f"at {_hm(hourly)}") + \
            " this session's listener checks for it (then every hour) and installs it in the background"
    else:
        when = ("at the next typed prompt" if hourly <= now + 60 else f"at the first typed prompt after {_hm(hourly)}") + \
            " this session checks for it in the background (it has no listener, so with nobody typing it waits)"
    return (f"{when}; this session then runs it from its next turn, with no restart (a new hook list or skill text loads "
            "only with /reload-plugins or a new session, and the plugin says so then)")


def cmd_version(_args):
    """XLI-521: `datastash version`, read only: the version this session runs, the installed copies, the newest release
    this computer knows of and the last check. Fetches nothing, changes nothing, records nothing."""
    st = read_json(SELF_UPDATE_FILE, {})
    now = time.time()
    project = session_here()
    _plugins, entries = installed_entries()
    if entries:
        inst = ", ".join(f"{scope_name(e)} {e['version']}" for e in entries)
        nxt = next_session_version(project, entries)
    else:
        inst, nxt = installed_version() or "not known (Claude Code's list can't be read)", None
    print("datastash version (read only: nothing fetched, changed or recorded)")
    print(f"running: {PLUGIN_VERSION or 'unknown'}")
    print(f"installed: {inst}" + (f"; a new session here loads {nxt}" if nxt else ""))
    newest = st.get("newest") if version_tuple(st.get("newest")) else None
    print(f"newest known: {newest or 'not known yet (no check has recorded it)'}")
    fin = _self_update_finished_at(st)
    if st.get("result") == "checking":
        began = st.get("checked_at")
        print("last check: one is running now (started "
              + (time.strftime("%Y-%m-%d %H:%M", time.localtime(began)) if isinstance(began, (int, float)) else "?")
              + f", by {_clean(st.get('trigger') or 'a session start', 20)})")
    elif fin is not None:
        res = _clean(st.get("result") or "unknown", 40)
        word = SELF_UPDATE_LOG_RESULTS.get(res) or "error"
        print(f"last check: {time.strftime('%Y-%m-%d %H:%M', time.localtime(fin))} ({int(max(0, now - fin) // 60)} min "
              f"ago), started by {_clean(st.get('trigger') or 'a session start', 20)}; result: {word}"
              + ("" if word == res else f" ({res})")
              + (f", installed {st.get('updated_to')}" if word == "installed" and st.get("updated_to") else ""))
    else:
        print("last check: none recorded on this computer")
    if not self_update_on():
        print("self-update: off (the person's own choice); typing \"turn on self-update\" turns it back on.")
    elif not installed_from_marketplace():
        print("self-update: this copy is not one Claude Code installed from the datastash marketplace, so it does not "
              "update itself.")
    else:
        hourly, start = self_update_next(st, now)
        print("next check: at a new session's start" + ("" if start <= now else f" after {_hm(start)}")
              + "; in a running session, by its listener or at a typed prompt"
              + ("" if hourly <= now else f" after {_hm(hourly)}") + ".")
    print(f"log: {_tilde(SELF_UPDATE_LOG)} (one line per check)")
    return 0


def self_update_locked(tidy=True, force=False, trigger="hour"):
    """One self_update pass under the self-update lock (another session checking: "busy"); its result, or None after a
    fault. XLI-475: doctor runs the same pass (its own wait, the same pin and off rules). XLI-521: one log line each."""
    lock, res = None, None
    try:
        ensure_dirs()
        lock = os.open(os.path.join(STATE, "self-update.lock"), os.O_WRONLY | os.O_CREAT, 0o600)
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # another session is checking: leave it to that one
            except OSError:
                res = "busy"
                return res
        try:
            res = self_update(force=True, trigger=trigger) if force else self_update(trigger=trigger)
        finally:
            moved = tidy_old_versions() if tidy else []  # XLI-435 #4: under the same lock, so one session moves them
            if moved:
                log("status", f"self-update: old plugin folders moved to {VERSIONS_TRASH}: {', '.join(moved)}")
    except Exception:  # noqa: BLE001  never a failed hook
        pass
    finally:
        if lock is not None:
            os.close(lock)
        self_update_log_line(trigger, res)
    return res


# XLI-435 #4: old version folders of the plugin in Claude Code's cache (<plugins>/cache/datastash/datastash/<version>)
# are moved aside, never deleted: into the datastash folder's trash (a folder of this user, on the same disk, else left
# where it is). Kept: the newest one (XLI-500; was two), the copy this process runs, and any folder a running Claude
# Code still uses (a .in_use/<pid> marker of a live process; a marker that can't be read counts as in use), and every
# version Claude Code's installed_plugins.json lists for datastash in any scope (user, project or local, for any project
# path; read only), and the version each live session's own start record names (XLI-1288). When installed_plugins.json
# is missing, can't be read or has a shape this does not know, nothing is moved. Only
# <plugins>/cache/datastash/datastash is ever read here: no other plugin's cache.
VERSIONS_KEPT = 1  # XLI-500: the newest one (and the one this process runs); was the newest two
VERSIONS_TRASH = os.path.join(CONF, "trash", "plugin-versions")


def _folder_in_use(folder):
    d = os.path.join(folder, ".in_use")
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    for n in names:
        if not n.isdigit() or int(n) <= 1 or _alive(int(n)):
            return True
    return False


def _installed_versions(plugins):
    """Every datastash version installed_plugins.json in the plugins folder lists, in any scope (a set of version names),
    or None when the file is missing, can't be read or has a shape not known here (then nothing may be moved)."""
    try:
        with open(os.path.join(plugins, "installed_plugins.json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    rows = d.get("plugins") if isinstance(d, dict) else None
    rows = rows.get(PLUGIN_ID) if isinstance(rows, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    out = set()
    for r in rows:
        v = r.get("version") if isinstance(r, dict) else None
        if not isinstance(v, str) or not version_tuple(v):
            return None
        out.add(v)
        p = r.get("installPath")
        if isinstance(p, str) and p:
            out.add(os.path.basename(os.path.normpath(p)))
    return out


def tidy_old_versions(base=None):
    """Moves this plugin's unused old version folders to VERSIONS_TRASH. The list of versions moved; never raises."""
    moved = []
    try:
        root = os.path.realpath(os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
        if base is None:
            if not installed_from_marketplace(root):
                return moved  # a development copy: not Claude Code's cache
            base = os.path.dirname(root)
        names = [n for n in os.listdir(base) if version_tuple(n) and os.path.isdir(os.path.join(base, n))
                 and not os.path.islink(os.path.join(base, n))]
        names.sort(key=version_tuple)
        installed = _installed_versions(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(base)))))
        if installed is None:
            return moved  # Claude Code's list of installed versions can't be read: keep every folder
        keep = set(names[-VERSIONS_KEPT:]) | {os.path.basename(root)} | installed
        try:  # XLI-506: the copy each running, switched session loaded: its hooks still start there
            for _sid, r in _live_run_records():  # review 1: the copy it loaded and the copy it runs now
                keep |= {os.path.basename(str(r.get("loaded_root") or "")), str(r.get("version"))}
            keep.add(os.path.basename(os.environ.get("DATASTASH_LOADED_ROOT") or ""))
            for n in os.listdir(STATE):  # XLI-1288: the copy each live session started on (record_session_plugin's record)
                m = re.fullmatch(r"session-plugin-(\d+)-(.+)\.json", n)
                if m and _alive(int(m.group(1))) and re.sub(
                        r"[^A-Za-z0-9]", "_", str(_proc_start(int(m.group(1)))))[:40] == m.group(2):
                    keep.add(str(read_json(os.path.join(STATE, n), {}).get("version")))
        except Exception:  # noqa: BLE001
            return moved
        for n in names:
            folder = os.path.join(base, n)
            if n in keep or _folder_in_use(folder):
                continue
            os.makedirs(VERSIONS_TRASH, mode=0o700, exist_ok=True)
            dest = os.path.join(VERSIONS_TRASH, f"{n}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
            try:
                os.rename(folder, dest)  # same disk only: a move, never a copy and delete
                moved.append(n)
            except OSError:
                continue
    except Exception:  # noqa: BLE001  housekeeping only
        pass
    return moved


# ------------------------------------------------------------------ 1.0.17: Claude Code's own marketplace auto-update
# Claude Code updates a marketplace's plugins by itself (in an interactive session, a random wait of up to 10 minutes
# after the first message; the new version loads at the next start or /reload-plugins) only when auto-update is on for
# that marketplace, and it is off by default for a third-party one like datastash. marketplace.json has no field for it.
# /datastash:install turns it on the way the /plugin Marketplaces toggle does (Claude Code docs, plugins/loading
# "Which marketplaces and plugins auto-update"): `autoUpdate` on the datastash entry of the plugins folder's
# known_marketplaces.json, and, only when the person's user settings (~/.claude/settings.json) already declare the
# datastash marketplace under extraKnownMarketplaces, on that one entry there too (it is read first). Nothing else in
# either file changes: the one value is edited in the file's own text (formatting kept), checked by parsing the result,
# written atomically over a backup (<file>.datastash-backup), file mode kept, a symlinked file written at its target.
# Never another marketplace, permissions or hooks. A file this user can't write (a root-owned settings file) is never
# replaced: when the setting is not on for the computer then, the next-best documented scope is this folder's own local
# settings (.claude/settings.local.json, the datastash entry only) and the line says "in this folder only"; when nothing
# can be written it says so, and the install still finishes. While the person's settings turn Claude Code's updates off
# (DISABLE_UPDATES, DISABLE_AUTOUPDATER, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC, unless FORCE_AUTOUPDATE_PLUGINS) the
# plugin writes nothing and says so. The install records what it changed (datastash-autoupdate.json beside the plugin's
# folder: files, entries and the values before, nothing secret); the /datastash:uninstall that removes the last agent on this computer puts back exactly
# that: a value the person had already set is left alone, a key or entry install added is taken out, a folder file it
# made is moved aside. With no record (an install before 1.0.17) the setting is left as it is, and the line says so.
# The hourly self-update at session start stays as the backstop.
AUTOUPDATE_ON_LINE = "Auto-update is on for datastash."
AUTOUPDATE_OFF_LINE = "Auto-update is off for datastash."
AUTOUPDATE_ENV_LINE = "Auto-update is turned off on this computer by your settings."
AUTOUPDATE_FOLDER_LINE = "Auto-update is on for datastash in this folder only."
AUTOUPDATE_FAILED_LINE = "Couldn't turn on auto-update here; datastash still checks for updates when a session starts."
AUTOUPDATE_ENV_OFF = ("DISABLE_UPDATES", "DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
AUTOUPDATE_ENV_FORCE = "FORCE_AUTOUPDATE_PLUGINS"
AUTOUPDATE_BACKUP = ".datastash-backup"


def _env_on(v):
    return isinstance(v, (str, int, bool)) and str(v).strip().lower() in ("1", "true", "yes", "on")


def autoupdate_env_off():
    """True when this computer's settings turn Claude Code's plugin auto-update off: the variables in this process (Claude
    Code passes its environment to hooks) or in the user settings' "env" block (read only)."""
    envs = [os.environ]
    e = read_json(os.path.join(CLAUDE_DIR, "settings.json"), {}).get("env")
    if isinstance(e, dict):
        envs.append(e)
    if any(_env_on(x.get(AUTOUPDATE_ENV_FORCE)) for x in envs):
        return False
    return any(_env_on(x.get(k)) for x in envs for k in AUTOUPDATE_ENV_OFF)


def claude_plugins_dir(root=None):
    """Claude Code's plugins folder: the one this copy was installed in (<plugins>/cache/datastash/datastash/<v>), else
    CLAUDE_CODE_PLUGIN_CACHE_DIR, else the plugins folder in Claude Code's config folder (claude_folder;
    XLI-645)."""
    root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
    if installed_from_marketplace(root):
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(root))))
    return os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(CLAUDE_DIR, "plugins")


_JSON_WS = " \t\r\n"


def _json_members(text, i):
    """The members of the JSON object whose "{" is at text[i]: [(key, key_start, value_start, value_end)], or None."""
    dec, out, n = json.JSONDecoder(), [], len(text)

    def ws(j):
        while j < n and text[j] in _JSON_WS:
            j += 1
        return j
    j = ws(i + 1)
    if j < n and text[j] == "}":
        return out
    while j < n and text[j] == '"':
        key, k_end = dec.raw_decode(text, j)
        c = ws(k_end)
        if c >= n or text[c] != ":":
            return None
        v = ws(c + 1)
        _, v_end = dec.raw_decode(text, v)
        out.append((key, j, v, v_end))
        j = ws(v_end)
        if j < n and text[j] == "}":
            return out
        if j >= n or text[j] != ",":
            return None
        j = ws(j + 1)
    return None


def _json_find(text, path):
    """(start, end) of the object at path (a list of keys) in the JSON text, or None."""
    i = len(text) - len(text.lstrip(_JSON_WS))
    if i >= len(text) or text[i] != "{":
        return None
    end = None
    for key in path:
        ms = _json_members(text, i)
        hit = [m for m in ms or [] if m[0] == key]
        if not hit or text[hit[-1][2]] != "{":
            return None
        i, end = hit[-1][2], hit[-1][3]
    return i, end


def json_set(text, path, key, value):
    """The JSON text with only `key` of the object at `path` (a list of keys; [] is the whole file) set to `value`: the
    value replaced in place, or the member added first in that object, in its neighbours' indent. None when the object is
    not there, the text is not plain JSON, or the result would differ from the original by anything else."""
    try:
        whole = json.loads(text)
        at = _json_find(text, path)
        if at is None:
            return None
        ms = _json_members(text, at[0])
        if ms is None:
            return None
        lit = json.dumps(value)
        hit = [m for m in ms if m[0] == key]
        if hit:
            new = text[:hit[-1][2]] + lit + text[hit[-1][3]:]
        elif ms:
            k0 = ms[0][1]
            new = text[:k0] + json.dumps(key) + ": " + lit + "," + text[at[0] + 1:k0] + text[k0:]
        else:
            new = text[:at[0] + 1] + json.dumps(key) + ": " + lit + text[at[0] + 1:]
        obj = whole
        for p in path:
            obj = obj[p]
        obj[key] = value
        return new if json.loads(new) == whole else None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def json_set_flag(text, path, key, value):
    return json_set(text, path, key, bool(value))


def write_claude_file(path, text):
    """Replace a Claude Code file atomically: one backup of it as it was (<file>.datastash-backup, same mode), the new text
    written beside it with the same mode, then renamed over it. A symlinked file is written at its target."""
    real = os.path.realpath(path)
    if os.path.exists(real):
        if not os.access(real, os.W_OK):  # a root-owned or read-only file is the person's setup: never replaced
            raise PermissionError(errno.EACCES, "not writable", real)
        mode = stat.S_IMODE(os.stat(real).st_mode)
        shutil.copy2(real, real + AUTOUPDATE_BACKUP)
    else:  # a new file (the folder's own local settings): readable by this user only
        os.makedirs(os.path.dirname(real), exist_ok=True)
        mode = 0o600
    tmp = os.path.join(os.path.dirname(real), f".{os.path.basename(real)}.datastash.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _autoupdate_files():
    """[(file, path to the datastash entry)]: the user settings' extraKnownMarketplaces entry first (read first by Claude
    Code), then known_marketplaces.json."""
    return [(os.path.join(CLAUDE_DIR, "settings.json"), ["extraKnownMarketplaces", MARKETPLACE_NAME]),
            (os.path.join(claude_plugins_dir(), "known_marketplaces.json"), [MARKETPLACE_NAME])]


def _entry(path, keys):
    v = read_json(path, None)
    for k in keys:
        v = v.get(k) if isinstance(v, dict) else None
    return v if isinstance(v, dict) else None


def marketplace_autoupdate():
    """Claude Code's auto-update setting for the datastash marketplace from these two files, in Claude Code's order: True,
    False, or None when neither declares the marketplace."""
    found = False
    for path, keys in _autoupdate_files():
        e = _entry(path, keys)
        if e is None:
            continue
        found = True
        if isinstance(e.get("autoUpdate"), bool):
            return e["autoUpdate"]
    return False if found else None


# What install changed (paths and prior values, no secrets): beside the plugin's own folder, not in it, because the
# uninstall of the last agent takes that folder away (remove_box) before the setting is put back. Files install made go
# to the -removed folder beside it at uninstall (never deleted).
AUTOUPDATE_STATE = CONF.rstrip(os.sep) + "-autoupdate.json"
AUTOUPDATE_ASIDE = CONF.rstrip(os.sep) + "-removed"
AUTOUPDATE_LEFT_LINE = "Auto-update for datastash left as it was."
AUTOUPDATE_RESTORE_FAILED_LINE = "Couldn't put auto-update for datastash back as it was before the install."


def json_del(text, path, key):
    """The JSON text with only the member `key` of the object at `path` taken out, with the separator next to it (the
    exact text json_set adds first in an object, so a key install added goes back to the original bytes). None when it
    is not there once, the text is not plain JSON, or the result would differ by anything else."""
    try:
        whole = json.loads(text)
        at = _json_find(text, path)
        if at is None:
            return None
        ms = _json_members(text, at[0])
        if ms is None:
            return None
        idx = [n for n, m in enumerate(ms) if m[0] == key]
        if len(idx) != 1:
            return None
        n = idx[0]
        if len(ms) == 1:
            new = text[:ms[0][1]] + text[ms[0][3]:]
        elif n < len(ms) - 1:
            new = text[:ms[n][1]] + text[ms[n + 1][1]:]
        else:
            new = text[:ms[n - 1][3]] + text[ms[n][3]:]
        obj = whole
        for p in path:
            obj = obj[p]
        del obj[key]
        return new if json.loads(new) == whole else None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def _set_entry_flag(path, keys, on):
    """Set autoUpdate on the declared entry at keys in one file; True when it now holds that value."""
    e = _entry(path, keys)
    if e is None:
        return False
    if e.get("autoUpdate", False) is bool(on):
        return True
    try:
        with open(path) as f:
            new = json_set_flag(f.read(), keys, "autoUpdate", on)
        if new is None:
            return False
        write_claude_file(path, new)
    except OSError:
        return False
    return _entry(path, keys).get("autoUpdate") is bool(on)


def _local_settings(folder):
    return os.path.join(folder, ".claude", "settings.local.json")


def _set_local_autoupdate(folder, source):
    """The next-best documented scope: this folder's own local settings (.claude/settings.local.json), the datastash
    entry under extraKnownMarketplaces with the same source Claude Code already has, autoUpdate on. Only that entry
    changes; the file is made when there is none. True when it is now on."""
    path = _local_settings(folder)
    keys = ["extraKnownMarketplaces", MARKETPLACE_NAME]
    if _entry(path, keys) is not None:
        return _set_entry_flag(path, keys, True)
    if not isinstance(source, dict):
        return False
    try:
        text = "{}\n"
        if os.path.lexists(path):
            with open(path) as f:
                text = f.read()
        top = json.loads(text)
        if not isinstance(top, dict):
            return False
        entry = {"source": source, "autoUpdate": True}
        if isinstance(top.get("extraKnownMarketplaces"), dict):
            new = json_set(text, ["extraKnownMarketplaces"], MARKETPLACE_NAME, entry)
        elif "extraKnownMarketplaces" in top:
            return False
        else:
            new = json_set(text, [], "extraKnownMarketplaces", {MARKETPLACE_NAME: entry})
        if new is None:
            return False
        write_claude_file(path, new)
    except (OSError, ValueError):
        return False
    return (_entry(path, keys) or {}).get("autoUpdate") is True


def _au_record():
    """What the 1.0.17+ installs on this computer changed: [{file, keys, had, was} for a value set on, or {file, keys,
    added: "entry" | "parent" | "file", dir} for a folder entry made], plus bak (the backup file was made too). None when
    there is no record (an install from before 1.0.17)."""
    r = read_json(AUTOUPDATE_STATE, None)
    if not isinstance(r, dict) or r.get("v") != 2 or not isinstance(r.get("changes"), list):
        return None
    return [c for c in r["changes"] if isinstance(c, dict) and isinstance(c.get("file"), str)
            and os.path.isabs(c["file"]) and isinstance(c.get("keys"), list)
            and all(isinstance(k, str) for k in c["keys"])]


def _au_save(changes):
    os.makedirs(os.path.dirname(AUTOUPDATE_STATE), mode=0o700, exist_ok=True)
    write_private(AUTOUPDATE_STATE, json.dumps({"v": 2, "changes": changes}, indent=1) + "\n")


def _au_change(changes, c, write):
    """Record the change c first (so uninstall can always undo it), then make it with write(); a change that did not
    happen is taken out of the record again. A file and entry an earlier install already recorded keep that first record
    (the state before datastash), so a second install never takes datastash's own value for the person's."""
    if any(x["file"] == c["file"] and x["keys"] == c["keys"] for x in changes):
        return write()
    c["bak"] = not os.path.lexists(os.path.realpath(c["file"]) + AUTOUPDATE_BACKUP)
    try:
        _au_save(changes + [c])
    except OSError:
        return False  # no record, no change: it could not be put back
    if write():
        changes.append(c)
        return True
    try:
        _au_save(changes)
    except OSError:
        pass
    return False


def set_marketplace_autoupdate(on, folder=None, local=True):
    """Turn Claude Code's auto-update for the datastash marketplace on (install) or put it back (on=False: the uninstall
    of the last agent here; see restore_marketplace_autoupdate). On: "env" (the person's settings keep it off; nothing
    written), "on" (that is now the setting for this computer), "folder" (on only in this folder's local settings: the
    user settings or the /plugin toggle's file could not be written), "missing" (no datastash marketplace here) or
    "failed" (no scope could be written; with local=False the folder's own settings are never tried). Only what was
    changed is recorded; a value already on is left alone."""
    if not on:
        return restore_marketplace_autoupdate()
    if autoupdate_env_off():
        return "env"
    entries = [(p, k, _entry(p, k)) for p, k in _autoupdate_files()]
    if all(e is None for _, _, e in entries):
        return "missing"
    changes = _au_record() or []
    for p, k, e in entries:
        if e is not None and e.get("autoUpdate") is not True:
            c = {"file": p, "keys": k, "had": "autoUpdate" in e}
            if c["had"]:
                c["was"] = e["autoUpdate"]
            _au_change(changes, c, lambda p=p, k=k: _set_entry_flag(p, k, True))  # one unwritable file never stops the rest
    try:
        if _au_record() is None:
            _au_save(changes)  # nothing changed here: the record says so, and uninstall leaves the setting as it is
    except OSError:
        pass
    if marketplace_autoupdate() is True:
        return "on"
    if not local:  # XLI-446: the session start never writes into a project folder
        return "failed"
    folder = folder or os.getcwd()
    if not (folder and os.path.isabs(folder)):
        return "failed"
    source = next((e.get("source") for _, _, e in entries if e is not None and isinstance(e.get("source"), dict)), None)
    path, keys = _local_settings(folder), ["extraKnownMarketplaces", MARKETPLACE_NAME]
    e = _entry(path, keys)
    if e is not None and e.get("autoUpdate") is True:
        return "folder"
    if e is not None:
        c = {"file": path, "keys": keys, "had": "autoUpdate" in e}
        if c["had"]:
            c["was"] = e["autoUpdate"]
    elif not os.path.lexists(path):
        c = {"file": path, "keys": keys, "added": "file", "dir": not os.path.lexists(os.path.dirname(path))}
    else:
        top = read_json(path, {})
        c = {"file": path, "keys": keys, "added": "entry" if isinstance(top.get("extraKnownMarketplaces"), dict)
             else "parent"}
    return "folder" if _au_change(changes, c, lambda: _set_local_autoupdate(folder, source)) else "failed"


def _au_aside(path):
    """Move a file datastash made out of the way (never deleted): into the -removed folder beside the plugin's own."""
    os.makedirs(AUTOUPDATE_ASIDE, mode=0o700, exist_ok=True)
    tag = hashlib.sha256(path.encode("utf-8", "surrogateescape")).hexdigest()[:12]
    shutil.move(path, os.path.join(AUTOUPDATE_ASIDE, f"{time.strftime('%Y%m%d%H%M%S')}-{tag}-{os.path.basename(path)}"))


def _au_undo(c):
    """Put back one recorded change: True when it was put back, None when there is nothing of datastash's left there
    (the person changed the value since, or the entry is gone: theirs, left alone), False when it could not be."""
    path, keys = c["file"], c["keys"]
    e = _entry(path, keys)
    if e is None or e.get("autoUpdate") is not True:
        return None
    real = os.path.realpath(path)
    try:
        with open(real) as f:
            text = f.read()
        added = c.get("added")
        if added in ("entry", "parent", "file"):
            if set(e) <= {"source", "autoUpdate"}:
                new = json_del(text, keys[:-1], keys[-1])
                if new is not None and added in ("parent", "file") and json.loads(new).get(keys[0]) == {}:
                    new = json_del(new, [], keys[0])
            else:  # the person added to the entry since: only the value datastash set goes
                new = json_del(text, keys, "autoUpdate")
            if new is not None and added == "file" and json.loads(new) == {}:
                _au_aside(real)
                if c.get("dir"):
                    try:
                        os.rmdir(os.path.dirname(real))  # only when empty: the folder datastash made for the file
                    except OSError:
                        pass
                return True
        elif c.get("had"):
            new = json_set(text, keys, "autoUpdate", c.get("was"))
        else:
            new = json_del(text, keys, "autoUpdate")
        if new is None:
            return False
        write_claude_file(real, new)
        if c.get("bak") and os.path.lexists(real + AUTOUPDATE_BACKUP):
            _au_aside(real + AUTOUPDATE_BACKUP)
    except (OSError, ValueError):
        return False
    return True


def restore_marketplace_autoupdate():
    """The uninstall of the last agent here: put back exactly what the installs changed, nothing else. "off" (put back,
    and it is now off), "left" (nothing of datastash's to put back: it was on before, or the person changed it since),
    "norecord" (an install from before 1.0.17: left as it is) or "failed" (something could not be put back; kept in the
    record for the next uninstall)."""
    changes = _au_record()
    if changes is None:
        return "norecord"
    keep, did = [], False
    for c in changes:
        r = _au_undo(c)
        if r is False:
            keep.append(c)
        did = did or r is True
    try:
        if keep:
            _au_save(keep)
        else:
            _drop(AUTOUPDATE_STATE)  # all put back: the record install made goes too
    except OSError:
        pass
    if keep:
        return "failed"
    return "off" if did and marketplace_autoupdate() is not True else "left"


def autoupdate_install_line(folder=None):
    """The install's auto-update line, after turning it on; None for a copy with no datastash marketplace (development).
    Never fails the install."""
    try:
        got = set_marketplace_autoupdate(True, folder)
    except Exception:  # noqa: BLE001  never in the install's way
        got = "failed"
    return {"on": AUTOUPDATE_ON_LINE, "env": AUTOUPDATE_ENV_LINE, "folder": AUTOUPDATE_FOLDER_LINE,
            "failed": AUTOUPDATE_FAILED_LINE}.get(got)


_AU_RESTORED = None  # this process's put-back result (one uninstall per hook run)
