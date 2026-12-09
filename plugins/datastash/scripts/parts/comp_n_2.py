def _placeholder_why():
    """Why the helper could not give this computer's login (plain words), for doctor and the agent line."""
    rec = read_json(LOGIN_FILE, {})
    store = rec.get("store") if isinstance(rec, dict) else None
    if store == "keychain" and sys.platform.startswith("linux"):
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and not os.environ.get("XDG_RUNTIME_DIR"):
            return ("the login is kept in the desktop keyring, which can't be opened in this launch (no "
                    "DBUS_SESSION_BUS_ADDRESS or XDG_RUNTIME_DIR: no desktop session)")
        return "the login is kept in the keyring, which did not answer"
    if store == "file":
        try:
            with open(LOGIN_REFRESH_FILE) as f:
                enc = f.read(64).startswith(CREDS_PREFIX)
        except OSError:
            enc = False
        if enc and _creds_tool() is None:
            return "the login file is encrypted with systemd-creds, which is not available in this launch"
        if enc:
            return "the encrypted login file could not be opened in this launch (systemd-creds refused or timed out)"
    return "datastash could not refresh the login just now (no answer in time, or the refresh was refused)"


def doctor_probe_lines(signed=None, project=None, probe=None):
    """doctor's connector lines (XLI-454): the hand-configured duplicates, the mark and its age, the cache, and the
    helper plus one real request, so doctor agrees with what a fresh session gets."""
    lines = []
    signed = login_present() if signed is None else signed
    seen = {}

    def run_probe():  # XLI-455: one helper run and one request, shared by the removal check and the lines below
        if "p" not in seen:
            seen["p"] = (probe or probe_connector)()
        return seen["p"]
    try:
        removed, left = remove_duplicate_connectors(project, signed, run_probe)
    except Exception:  # noqa: BLE001
        removed, left = [], []
    for d in removed:
        lines += [("problem", f"connector: Claude Code skipped the plugin's connector because {_dup_names([d])} is "
                              "configured by hand at the same URL."),
                  ("fixed", "removed it with claude mcp remove. Start a fresh session; the connector loads by itself.")]
    for d in left:
        lines += [("problem", f"connector: Claude Code skips the plugin's connector because {_dup_names([d])} is "
                              f"configured by hand at the same URL; {d['why']}.")]
        if not d.get("kept"):
            lines.append(("fix", _remove_cmd(d)))
    lines += dup_removed_lines()
    if not signed and not removed and not left:
        try:
            dups = duplicate_connectors(project)
        except Exception:  # noqa: BLE001
            dups = []
        for d in dups:
            lines.append(("note", f"connector: {_dup_names([d])} is configured by hand at the connector's URL, so Claude "
                                  "Code uses it instead of the plugin's connector."))
    age, writable = connector_mark_info()
    if writable is False:
        lines.append(("note", "connector: Claude Code's needs-auth cache (~/.claude/" + NEEDS_AUTH_CACHE + ") is not "
                              "writable by this user, so neither Claude Code nor the plugin can change it; a mark older "
                              "than 15 minutes is ignored by Claude Code, so this alone does not keep the connector out."))
    if age is not None:
        lines.append(("note" if not mark_fresh(age) else "problem",
                      f"connector: a needs-auth mark is there, {age // 3600} h {age % 3600 // 60} min old"
                      + (" (older than 15 minutes, so Claude Code ignores it)." if not mark_fresh(age) else
                         " (under 15 minutes: Claude Code skips the connector while it lasts).")))
    if not signed:
        return lines
    if probe is None and os.environ.get("DATASTASH_NO_NETWORK") == "1":
        return lines  # the offline tests: no helper run and no request
    try:
        p = run_probe()
    except Exception:  # noqa: BLE001
        p = {"helper": "failed", "status": None, "secs": 0.0, "why": ""}
    h, st, secs = p["helper"], p["status"], p["secs"]
    if h == "real" and st is not None and 200 <= st < 300:
        lines.append(("ok", f"connector: loads: its helper gave this computer's login ({secs} s) and datastash accepted "
                            "it." + (" (Claude Code still skips it because of the hand-configured server above.)"
                                     if left else "")))
    elif h == "real" and st in (401, 403):
        lines.append(("problem", f"connector: refused ({st}): its helper gave this computer's login but datastash did "
                                 "not accept it; the next refresh signs in again or says this computer was signed out."))
    elif h == "real":
        lines.append(("note", f"connector: its helper gave this computer's login ({secs} s), but datastash did not "
                              f"answer the request ({st or p.get('why') or 'no answer'})."))
    elif h == "placeholder":
        lines.append(("problem", f"connector: its helper gave the signed-out placeholder ({secs} s): "
                                 f"{_placeholder_why()}. The datastash command still works."))
    elif h == "timeout":
        lines.append(("problem", f"connector: its helper took longer than Claude Code's {HELPER_TIMEOUT} s, so Claude Code "
                                 "gets no header."))
    elif h == "none":
        lines.append(("problem", "connector: its helper gave no header on this signed-in computer."))
    else:
        lines.append(("problem", "connector: its helper failed to run here."))
    return lines


def _session_plugin_path(proc):
    return os.path.join(STATE, f"session-plugin-{int(proc[0])}-{re.sub(r'[^A-Za-z0-9]', '_', str(proc[1]))[:40]}.json")


def record_session_plugin(me):
    """At session start (a hook runs from the plugin copy the session loaded): which version this Claude Code process
    runs. Records of processes that are gone are dropped."""
    if me is None or me.get("proc") is None or version_tuple(PLUGIN_VERSION) is None:
        return
    try:
        ensure_dirs()
        write_private(_session_plugin_path(me["proc"]), json.dumps({"version": PLUGIN_VERSION, "at": int(time.time())}))
        for n in os.listdir(STATE):
            m = re.fullmatch(r"session-plugin-(\d+)-.*\.json", n)
            if m and int(m.group(1)) != int(me["proc"][0]) and not _alive(int(m.group(1))):
                _drop(os.path.join(STATE, n))
    except (OSError, ValueError):
        pass


def _in_use_version(pid):
    """The version folder of datastash that holds Claude Code's in-use marker for this process (.in_use/<pid>), or None."""
    for d in _claude_dirs():
        base = os.path.join(d, "plugins", "cache", "datastash", "datastash")
        try:
            names = os.listdir(base)
        except OSError:
            continue
        found = [v for v in names if version_tuple(v) and os.path.lexists(os.path.join(base, v, ".in_use", str(pid)))]
        if found:
            return max(found, key=version_tuple)
    return None


def session_loaded_version(me=None):
    """(version, how) of the plugin this Claude Code session actually loaded: its session start's own record, else
    Claude Code's in-use marker; (None, None) when neither says (outside a session, or a session that started before
    1.0.31)."""
    try:
        me = me or this_session()
        if me.get("proc") is None:
            return None, None
        rec = read_json(_session_plugin_path(me["proc"]), {})
        if version_tuple(rec.get("version")):
            return rec["version"], "session"
        v = _in_use_version(me["proc"][0])
        return (v, "marker") if v else (None, None)
    except Exception:  # noqa: BLE001
        return None, None


def new_session_line(inp, me):
    """XLI-434: a session (often a resumed one) that runs an older copy than Claude Code has installed: the person's
    one plain line, once per session, else None. XLI-475: only when a new session in this folder really loads that newer
    copy (the first entry of Claude Code's list that applies here), never the newest entry of another scope."""
    entries = installed_entries()[1]
    disk = next_session_version(project_of(inp if isinstance(inp, dict) else {}), entries)
    if not (version_tuple(disk) and version_tuple(PLUGIN_VERSION) and version_tuple(disk) > version_tuple(PLUGIN_VERSION)):
        return None
    if any(version_tuple(e["version"]) > version_tuple(disk) for e in entries or []):
        return None  # a new session here would load a copy, but not the newest one: self-update brings it up first
    sid = _sid(inp) or (me or {}).get("sid")
    if not sid:
        return None
    mark = os.path.join(STATE, f"new-session-told-{sid}")
    if os.path.exists(mark):
        return None
    try:
        ensure_dirs()
        write_private(mark, json.dumps({"at": int(time.time()), "version": disk}))
    except OSError:
        return None
    prune_new_session_marks()
    return NEW_SESSION_LINE.format(version=disk)


NEW_SESSION_MARK_DAYS = 7


def prune_new_session_marks(keep_sid=None):
    """XLI-435 (1.0.31 review): the new-session-told-<sid> marks older than a week go (a session's own goes at its end).
    Never raises."""
    try:
        for n in os.listdir(STATE):
            if not n.startswith("new-session-told-") or n == f"new-session-told-{keep_sid}":
                continue
            p = os.path.join(STATE, n)
            try:
                if time.time() - os.lstat(p).st_mtime > NEW_SESSION_MARK_DAYS * 86400:
                    _drop(p)
            except OSError:
                pass
    except OSError:
        pass
