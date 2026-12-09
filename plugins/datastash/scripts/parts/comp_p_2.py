def _seen_path(sid):
    return os.path.join(STATE, f"hooks-seen-sid-{sid}")


def hook_heartbeat(event, inp, throttle=0):
    """A hook ran: record the event and time (machine-wide) and that this session's hooks fire. Never raises."""
    try:
        sid = inp.get("session_id") if isinstance(inp, dict) else None
        sid = sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None
        seen = sid is not None and os.path.exists(_seen_path(sid))
        if throttle and (seen or sid is None):
            try:
                if time.time() - os.stat(HEARTBEAT).st_mtime < throttle:
                    return
            except OSError:
                pass
        ensure_dirs()
        rec = json.dumps({"event": event, "at": int(time.time())})
        write_private(HEARTBEAT, rec)
        if sid is not None and not seen:
            write_private(_seen_path(sid), rec)
    except Exception:
        pass


def _tilde(p):
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + os.sep) else p


def _q(p):
    return shlex.quote(p)


def _user():
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return str(os.getuid())


def _owner(uid):
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name
    except (ImportError, KeyError):
        return f"user {uid}"


def _finding(fid, problem, steps, cmd=None, sudo=False, wake=False, after=""):
    return {"id": fid, "problem": problem, "steps": steps, "cmd": cmd, "sudo": sudo, "wake": wake, "after": after}


def finding_line(f):
    """The one AI-facing line for a finding: the problem, the owner's question, the exact fix and the instructions."""
    s = f"{SETUP_NOTE}: {f['problem']}"
    if f["cmd"]:
        s += (f' Tell the person this in plain words, then ask exactly: "{FIX_ASK}" On yes: show the person this command, '
              f"then run it: {f['cmd']}")
        if f["sudo"]:
            s += (" (it needs admin rights: run it with sudo -n first; if sudo asks for a password, ask the person to run "
                  "the shown command in their own terminal and type their own password there; never ask for the "
                  "password in chat and never store it; if this user can't use sudo, give the instructions below for "
                  "the machine's admin instead)")
        s += "." + (f" {f['after']}" if f["after"] else "") + f' On "instructions": {f["steps"]}'
    else:
        s += f" Fix: {f['steps']}"
    if f["wake"]:
        s += " " + WATCH_FALLBACK
    return s


def _hooks_fired():
    """(ever, this_session, last record): has any plugin hook run on this machine, and in this session."""
    rec = read_json(HEARTBEAT, None)
    try:
        age = time.time() - os.stat(HEARTBEAT).st_mtime
    except OSError:
        return False, False, None
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    sid = sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None
    if sid is None:
        return True, None, rec  # outside a session: only the machine-wide answer
    return True, age < HEARTBEAT_FRESH_SECONDS or os.path.exists(_seen_path(sid)), rec


def _settings_files(project):
    out = [os.path.join(CLAUDE_DIR, "settings.json")]
    if project:
        for n in ("settings.json", "settings.local.json"):
            p = os.path.join(os.path.realpath(project), ".claude", n)
            if os.path.realpath(p) not in [os.path.realpath(x) for x in out]:
                out.append(p)
    return out


def _lstat(path):
    return os.lstat(path)


def _file_findings(path, label, wake_broken, kind="file", mode=None):
    """Ownership and access findings for one path (a settings file, a folder or a key file)."""
    try:
        st = _lstat(path)
    except FileNotFoundError:
        return []
    except OSError:
        return [_finding("unreadable", f"{label} ({_tilde(path)}) can't be checked by this user.",
                         f"have the machine's admin give this user access to {_tilde(path)}, then restart Claude Code.")]
    me, user, qp = os.getuid(), _user(), _q(path)
    is_dir = stat.S_ISDIR(st.st_mode)
    want = mode or ("u+rwx" if is_dir else "u+rw")
    rec = " -R" if is_dir else ""
    restart = "Then the person restarts Claude Code." if kind != "key" else ""
    if kind == "key":
        want = "600"
    if kind == "project_settings":
        # Claude Code only reads a project's settings: another owner (a shared checkout, a container mount) is fine
        # as long as this user can read it and it is valid JSON.
        if not os.access(path, os.R_OK):
            return [_finding("unreadable", f"{label} ({_tilde(path)}) can't be read by this user, so Claude Code "
                             "skips it.", f"have the file's owner or the machine's admin let this user read "
                             f"{_tilde(path)}, then restart Claude Code.", cmd=f"sudo chmod a+r {qp}", sudo=True,
                             wake=wake_broken, after=restart)]
        return _json_findings(path, label, wake_broken)
    if st.st_uid != me and (me != 0 or kind == "key"):  # root can use any settings file; keys must be its own
        effect = ("so the plugin's automatic parts are off" if wake_broken else
                  "so Claude Code can't save settings there and the plugin's automatic parts can stop working")
        if kind == "key":
            effect = "so datastash won't use it"
        elif kind == "dir":
            effect = "so datastash can't save its keys and wake state" if "datastash" in label else effect
        lead = "datastash can't wake this session: " if wake_broken and kind != "key" else ""
        return [_finding("other_owner", f"{lead}{label} ({_tilde(path)}) belongs to another user ({_owner(st.st_uid)}), {effect}.",
                         f"have the machine's admin give this user ({user}) ownership of {_tilde(path)}"
                         f"{' and everything in it' if is_dir else ''}, then restart Claude Code.",
                         cmd=f"sudo chown{rec} {_q(user)} {qp} && chmod {want} {qp}", sudo=True,
                         wake=wake_broken and kind != "key", after=restart)]
    if kind == "key":
        out = []
        if not stat.S_ISREG(st.st_mode):
            out.append(_finding("key_not_file", f"{label} ({_tilde(path)}) is not a plain file, so datastash won't use it.",
                                "move it out of the way and get a new key as the datastash-agent skill says."))
        elif st.st_mode & 0o077:
            out.append(_finding("key_mode", f"{label} ({_tilde(path)}) can be read by other users (mode "
                                f"{oct(st.st_mode & 0o777)[2:]}), so datastash won't use it.",
                                f"make it private to this user: chmod 600 {qp}.", cmd=f"chmod 600 {qp}"))
        return out
    # The owner's mode bits, not os.access: Claude Code's sandbox mounts its own settings read-only for commands, which
    # must not read as a problem (the file is this user's and Claude Code itself can write it).
    need = 0o700 if is_dir else 0o600
    if kind == "settings" and not wake_broken:
        need = 0o400  # a deliberately read-only settings file is fine while the hooks fire
    if st.st_mode & need != need and me != 0:
        lead = "datastash can't wake this session: " if wake_broken else ""
        return [_finding("no_access", f"{lead}{label} ({_tilde(path)}) isn't readable and writable by this user, so "
                         "Claude Code can't use it fully and the plugin's automatic parts can be off.",
                         f"give this user read and write access: chmod {want} {qp}, then restart Claude Code.",
                         cmd=f"chmod {want} {qp}", wake=wake_broken, after=restart)]
    if kind == "settings":
        return _json_findings(path, label, wake_broken)
    return []


def _json_findings(path, label, wake_broken):
    try:
        with open(path) as fh:
            json.load(fh)
    except ValueError as e:
        where = f" (line {e.lineno})" if hasattr(e, "lineno") else ""
        return [_finding("bad_json", f"{label} ({_tilde(path)}) is not valid JSON{where}, so Claude Code can ignore "
                         "it and the plugin's automatic parts can be off.",
                         f"fix the JSON syntax error{where} in {_tilde(path)}, keeping every setting, then restart "
                         "Claude Code.", wake=wake_broken)]
    except OSError:
        pass
    return []


def _plugin_enabled(project, full=False):
    """(value, path): the effective enabledPlugins entry for datastash (local over project over user), or (None, None).
    With full: (value, path, plugin id, scope) for the fix command."""
    val, where, pid, scope = None, None, None, None
    for i, p in enumerate(_settings_files(project)):
        plugs = read_json(p, {}).get("enabledPlugins")
        if isinstance(plugs, dict):
            for k, v in plugs.items():
                if isinstance(k, str) and k.split("@", 1)[0] == "datastash":
                    val, where, pid = v, p, k
                    scope = "user" if i == 0 else ("local" if p.endswith("settings.local.json") else "project")
    return (val, where, pid, scope) if full else (val, where)
