# Claude Code 2.1.332 keeps a "needs authentication" mark per MCP server in <config dir>/mcp-needs-auth-cache.json. For a
# server with a headersHelper the mark lasts 15 minutes, and while it lasts EVERY new or resumed session skips that server
# without running its helper ("Skipping connection (cached needs-auth)"), so the connector shows only its Authenticate
# step although this computer is signed in. A session that started before the email-code sign-in (or a helper that could
# not get a token in time) leaves that mark. A running session never takes the new header by itself: its connector stays
# at "needs authentication" until /mcp reconnects it; a new session runs the helper again. So, once this computer is
# signed in, the plugin removes its own connector's mark (only that one entry, nothing else in the file): at the sign-in,
# at each session start and at each turn's end. The next session (new or resumed) connects with the computer's login.
CONNECTOR_SERVER_KEY = "plugin:datastash:datastash"
NEEDS_AUTH_CACHE = "mcp-needs-auth-cache.json"
NEXT_SESSION_LINE = "The datastash command works now; the connector's tools come with your next session."
NEW_SESSION_LINE = "Start a new session to use datastash {version}."


def _claude_dirs():
    """Claude Code's config folder: claude_folder's (XLI-645)."""
    return [CLAUDE_DIR]


def clear_connector_auth_mark(signed_in_now=None):
    """Removes this plugin's connector from Claude Code's needs-auth cache, only while this computer has a datastash
    login (else the mark is right). Touches no other entry; a file that is not this user's plain file is left alone.
    True when an entry was removed. Never raises. XLI-435 (1.0.31 review): the cache file is read first, so a turn's end
    with no mark in it never runs the sign-in check (on macOS, a keychain read)."""
    removed, checked = False, None
    for d in _claude_dirs():
        p = os.path.join(d, NEEDS_AUTH_CACHE)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > (1 << 20):
                continue
            with open(p) as f:
                data = json.loads(f.read())
            if not isinstance(data, dict) or CONNECTOR_SERVER_KEY not in data:
                continue
            if checked is None:
                try:
                    checked = bool(login_present() if signed_in_now is None else signed_in_now)
                except Exception:  # noqa: BLE001
                    checked = False
            if not checked:
                return removed
            data.pop(CONNECTOR_SERVER_KEY, None)
            tmp = f"{p}.datastash-{os.getpid()}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), stat.S_IMODE(st.st_mode))
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(data))
            os.replace(tmp, p)
            removed = True
        except (OSError, ValueError):
            _drop(f"{p}.datastash-{os.getpid()}.tmp")
    return removed


# XLI-448 (EPM 11-28): Claude Code reads its needs-auth cache when it dials its connectors, at the very start of a
# session and before any SessionStart hook has run (real 2.1.332 debug log: the connector's helper is started ~20 ms before
# the first hook, and a marked connector is skipped without its helper). So a mark that is fresh when a session starts
# skips the connector for that WHOLE session, even on a signed-in computer: the session-start clear above helps only the
# next session, and in 2.1.332 nothing an agent may do reconnects it in that session (a ToolSearch for its name does not
# dial a connector with a headersHelper again, and its authenticate tool starts an OAuth sign-in for the person). So the
# mark is removed as early as possible (sign-in, session start, each turn's end, and the listener's background loop every
# ~20 s), and when the session start removed one, the agent is told plainly: the datastash command works now and a
# fresh session loads the connector by itself; never a person step.
RECONNECT_AI = ("datastash note (connector; the plugin's own fix): this session started while Claude Code still had the "
                "datastash connector marked \"needs sign-in\", but this computer IS signed in to datastash, so the plugin "
                "removed that stale mark. Claude Code skipped the connector for this session only: use the datastash "
                "command meanwhile (it works now), and start a fresh session at your next seam; the connector loads by "
                "itself there. Nothing for the person to do: never call the connector's authenticate tool, and never ask "
                "the person to sign in, to type dds sync or /datastash:install, or to use /mcp.")
# XLI-448: doctor names a stale mark on a signed-in computer as a problem and removes it (this connector's entry only).
MARK_PROBLEM = "connector marked needs sign-in while this computer is signed in"
MARK_FIXED = ("removed that mark (the datastash entry only). Start a fresh session; the connector loads by itself. "
              "Nothing for the person to do.")


def connector_mark_present():
    """True when Claude Code's needs-auth cache holds this connector's entry (any config folder the plugin reads)."""
    for d in _claude_dirs():
        try:
            with open(os.path.join(d, NEEDS_AUTH_CACHE)) as f:
                data = json.loads(f.read(1 << 20))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and CONNECTOR_SERVER_KEY in data:
            return True
    return False


def doctor_connector_lines(signed=None):
    """doctor's lines for the connector's needs-auth mark: [] when there is none or this computer is not signed in."""
    try:
        if not connector_mark_present():
            return []
        if not (login_present() if signed is None else signed):
            return []
        age, _w = connector_mark_info()
        fixed = clear_connector_auth_mark(True)
    except Exception:  # noqa: BLE001
        return []
    if age is not None and not mark_fresh(age):  # XLI-454: Claude Code ignores a mark past 15 minutes
        return [("note", f"connector: an old needs-auth mark ({age // 3600} h {age % 3600 // 60} min; Claude Code ignores "
                         "it after 15 minutes) " + ("was removed." if fixed else "is there; it can't be removed here."))]
    return [("problem", MARK_PROBLEM + "."), ("fixed", MARK_FIXED if fixed else
             "the mark could not be removed here (the cache file is not this user's plain file).")]


# ------------------------------------------------------------------ XLI-454: what really keeps the connector out
# EPM 11-28, reproduced with real Claude Code 2.1.332 (test/e2e-connector-454.sh): a needs-auth mark older than 15 minutes
# is ignored (the helper runs, gives this computer's login and the connector loads), with the cache file or ~/.claude
# unwritable too. What does keep the connector out on a signed-in computer: a MANUALLY configured MCP server at the
# connector's URL (`claude mcp add ... datastash https://getdatastash.com/mcp`, user or local scope in ~/.claude.json, or
# a project .mcp.json). Claude Code then drops the plugin's connector before it dials ("Suppressing plugin MCP server
# "plugin:datastash:datastash": duplicates manually-configured "datastash"") and dials the manual one instead, which has
# no helper and so needs its own OAuth sign-in: the session shows only its authenticate / complete_authentication tools,
# and its needs-auth mark is keyed by that server's own name ("datastash"), which the 1.0.44 clearing never touched.
# So, on a signed-in computer, the plugin removes such a duplicate itself with Claude Code's own `claude mcp remove`
# (user or local scope, only one with no headers or helper of its own, only when ~/.claude.json is this user's to
# write); anything it may not remove is named plainly, with who can remove it. doctor also does what Claude Code does:
# runs the connector's helper the same way and makes one real request with its header (never printed or logged).
CONNECTOR_MARK_TTL = 15 * 60  # Claude Code 2.1.332: a headersHelper server's needs-auth mark counts for 15 minutes
HELPER_TIMEOUT = 10  # Claude Code 2.1.332 runs a headersHelper for at most 10 s
SESSION_PROBE_BUDGET = 4.0  # XLI-455: the session-start confirm check (helper plus request) ends within this, well
                            # inside the 10 s SessionStart hook; past it the entry is kept, "not checked in time"
DUPLICATE_REMOVE_TIMEOUT = 6


def _url_sig(url):
    """XLI-455 (1.0.50 review M1): Claude Code's own duplicate signature for a URL server, no broader: the WHATWG form
    (scheme and host in lower case, no default port), the fragment dropped and ONE trailing slash removed. A URL with
    a user or password (user:pass@), a ?query or a host ending in a dot keeps those in Claude Code's signature, so it is
    never the connector's: None (not matched). A look-alike Claude Code would fold (full-width, dot segments) is not
    matched either: narrower is safe, nothing is removed that Claude Code keeps."""
    try:
        raw = str(url).strip().split("#", 1)[0]
        u = urllib.parse.urlsplit(raw)
        if "@" in u.netloc or "?" in raw or u.hostname is None or u.hostname.endswith("."):
            return None
        scheme = u.scheme.lower()
        port = "" if u.port in (None, 443 if scheme == "https" else 80 if scheme == "http" else -1) else f":{u.port}"
    except ValueError:
        return None
    path = u.path or "/"
    path = path[:-1] if path.endswith("/") else path
    return f"{scheme}://{u.hostname.lower()}{port}{path}"


_DUP_KEEP_OUT = re.compile(r"header|secret|token|password|env", re.I)


def _dup_readd_cfg(cfg):
    """The hand-added entry as `claude mcp add-json` takes it back: only its own settings (never headers, a secret or
    a token: an entry with headers of its own is never removed anyway)."""
    out = {}
    for k, v in cfg.items():
        if _DUP_KEEP_OUT.search(str(k)):
            continue
        if isinstance(v, dict):
            v = {a: b for a, b in v.items() if not _DUP_KEEP_OUT.search(str(a))}
        out[str(k)] = v
    return out


def duplicate_connectors(project=None):
    """Manually configured MCP servers at the datastash connector's URL, which make Claude Code drop the plugin's own
    connector: [{name, scope, where, own_auth}]. Reads only Claude Code's config files (no secrets)."""
    want = _url_sig(CONNECTOR_URL)
    project = os.path.realpath(project or session_here())
    out, bot = [], bot_mcp_entry(fixed_command_dir())  # XLI-999: a MausBot bot's own entry is datastash's, not by hand

    def add(servers, scope, where):
        if not isinstance(servers, dict):
            return
        for name, cfg in servers.items():
            # XLI-455: only an http or sse server, as Claude Code reads it: no type is a stdio server there (a command
            # plus a url with no type too), never a duplicate of the connector
            if not isinstance(cfg, dict) or cfg.get("type") not in ("http", "sse") or not isinstance(cfg.get("url"), str):
                continue
            if _url_sig(cfg.get("url")) == want and not (scope == "project" and cfg == bot):
                own = bool(cfg.get("headersHelper")) or bool(cfg.get("headers"))
                out.append({"name": str(name), "scope": scope, "where": where, "own_auth": own,
                            "cfg": _dup_readd_cfg(cfg)})

    user = read_json(CLAUDE_USER_CONFIG, {})
    if isinstance(user, dict):
        add(user.get("mcpServers"), "user", CLAUDE_USER_CONFIG)
        projects = user.get("projects") if isinstance(user.get("projects"), dict) else {}
        for path, pc in projects.items():
            if isinstance(pc, dict) and os.path.realpath(path) == project:
                add(pc.get("mcpServers"), "local", CLAUDE_USER_CONFIG)
    pj = read_json(os.path.join(project, ".mcp.json"), {})
    if isinstance(pj, dict):
        add(pj.get("mcpServers"), "project", os.path.join(project, ".mcp.json"))
    return out


def _user_config_writable():
    """(True, "") when ~/.claude.json is this user's plain file and writable; else (False, why)."""
    try:
        st = os.lstat(CLAUDE_USER_CONFIG)
    except OSError:
        return False, "it can't be read"
    if not stat.S_ISREG(st.st_mode):
        return False, "it is not a plain file"
    if st.st_uid != os.getuid():
        return False, f"it is owned by another user ({_owner_name(st.st_uid)}), so only that user or an admin can change it"
    if not os.access(CLAUDE_USER_CONFIG, os.W_OK):
        return False, "it is read-only"
    return True, ""


def _owner_name(uid):
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name
    except (ImportError, KeyError):
        return f"uid {uid}"


def _remove_cmd(d):
    return f"claude mcp remove {shlex.quote(d['name'])} -s {d['scope']}"


DUP_REMOVED_PATH = os.path.join(STATE, "connector-removed.json")  # XLI-455: each removal, kept for doctor
DUP_BACKUP_DIR = os.path.join(STATE, "backups")


def _dup_own_mark(name):
    """True when Claude Code's needs-auth cache has a mark for this hand-added server: its own sign-in is not working."""
    try:
        with open(os.path.join(CLAUDE_DIR, NEEDS_AUTH_CACHE)) as f:
            data = json.loads(f.read(1 << 20))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get(name), dict)


def _probe_works(p):
    return isinstance(p, dict) and p.get("helper") == "real" and isinstance(p.get("status"), int) and 200 <= p["status"] < 300


def _probe_why(p):
    """Why the plugin's own connector is not confirmed working from this launch (plain words, never the header)."""
    h = (p or {}).get("helper")
    if (p or {}).get("late"):
        return f"the check did not finish in time (the session start allows it {p.get('budget') or SESSION_PROBE_BUDGET:g} s)"
    if h == "real":
        st = p.get("status")
        return f"datastash did not accept its request ({st or p.get('why') or 'no answer'})"
    if h == "placeholder":
        return "its helper gave the signed-out placeholder here: " + _placeholder_why()
    if h == "timeout":
        return f"its helper took longer than Claude Code's {HELPER_TIMEOUT} s"
    if h == "none":
        return "its helper gave no header here"
    return "its helper could not be run here"


def _dup_backup():
    """A byte-for-byte copy of ~/.claude.json in the plugin's private state, before a removal: its path, or None."""
    try:
        os.makedirs(DUP_BACKUP_DIR, mode=0o700, exist_ok=True)
        with open(CLAUDE_USER_CONFIG, "rb") as f:
            data = f.read()
        stamp = time.strftime("claude.json.%Y%m%dT%H%M%SZ", time.gmtime())
        for i in range(100):
            p = os.path.join(DUP_BACKUP_DIR, f"{stamp}.{os.getpid()}" + (f".{i}" if i else ""))
            try:
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            return p
    except OSError:
        pass
    return None


def _dup_readd(d, project):
    cmd = f"claude mcp add-json {shlex.quote(d['name'])} {shlex.quote(json.dumps(d.get('cfg') or {}, sort_keys=True))} " \
          f"-s {d['scope']}"
    return f"cd {shlex.quote(project)} && {cmd}" if d["scope"] == "local" else cmd


def _dup_record(d, project, backup):
    """XLI-455: one lasting record of a removal (what, when, the backup, the exact command to add it back), shown by
    doctor; and one line in the plugin's log."""
    rec = {"name": d["name"], "scope": d["scope"], "where": d["where"], "at": int(time.time()), "backup": backup,
           "readd": _dup_readd(d, project)}
    try:
        got = read_json(DUP_REMOVED_PATH, {}).get("removed")
        got = [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []
        ensure_dirs()
        write_private(DUP_REMOVED_PATH, json.dumps({"removed": (got + [rec])[-10:]}))
    except OSError:
        pass
    log("status", f"connector: removed hand-added MCP server \"{_clean(d['name'], 64)}\" ({d['scope']} scope); backup "
                  f"{_tilde(backup) if backup else 'none'}; add it back: {rec['readd']}")
    return rec


def dup_removed_lines():
    """doctor's lasting note for each removal the plugin made (XLI-455), newest last."""
    got = read_json(DUP_REMOVED_PATH, {}).get("removed")
    out = []
    for r in got[-5:] if isinstance(got, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("at"), int):
            continue
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(r["at"]))
        b = r.get("backup")
        out.append(("note", f"connector: on {when} the plugin removed the hand-added MCP server "
                            f"\"{_clean(str(r.get('name')), 64)}\" ({r.get('scope')} scope, {_tilde(str(r.get('where')))}); "
                            f"backup: {_tilde(b) if isinstance(b, str) else 'none'}; to add it back: {r.get('readd')}"))
    return out


def remove_duplicate_connectors(project=None, signed=None, probe=None):
    """On a signed-in computer: removes each duplicate the plugin may remove (user or local scope, no headers or helper
    of its own, ~/.claude.json this user's) with Claude Code's own `claude mcp remove`. XLI-455 (1.0.50 review M2): an
    entry that may carry its own working sign-in (OAuth; it has no needs-auth mark of its own) is removed only once the
    plugin's own connector is confirmed working from this launch (probe: its helper gives a real header and one real
    request succeeds; run once, never shown); else it is kept, with why. Each removal leaves one lasting record (backup,
    re-add command) that doctor shows. Returns (removed, left), each a list of {name, scope, where, own_auth, why?}.
    Never raises."""
    try:
        dups = duplicate_connectors(project)
        if not dups:
            return [], []
        if not (login_present() if signed is None else signed):
            return [], []  # not signed in: the manual server's own sign-in may be the way in; leave it alone
        ok, why_not = _user_config_writable()
        claude = shutil.which("claude")
        project = os.path.realpath(project or session_here())
        removed, left, checked = [], [], None
        for d in dups:
            if d["scope"] == "project":
                left.append(dict(d, why="it is in this project's .mcp.json, a file of the project the plugin does not change"))
                continue
            if d["own_auth"]:
                left.append(dict(d, why="it carries headers of its own, so the plugin leaves it alone"))
                continue
            if not ok:
                left.append(dict(d, why=f"{_tilde(CLAUDE_USER_CONFIG)} can't be changed here: {why_not}"))
                continue
            if not claude:
                left.append(dict(d, why="the claude command is not on PATH here"))
                continue
            if not _dup_own_mark(d["name"]):
                if checked is None:
                    try:
                        checked = (probe or probe_connector)()
                    except Exception:  # noqa: BLE001
                        checked = {"helper": "failed", "status": None, "secs": 0.0, "why": ""}
                if not _probe_works(checked):
                    left.append(dict(d, kept=True, why="it may have a working sign-in of its own and the plugin's "
                                     f"connector is not confirmed working from this launch ({_probe_why(checked)}), so "
                                     "the plugin keeps it"))
                    continue
            backup = _dup_backup()
            if backup is None:
                left.append(dict(d, kept=True, why="the plugin could not make a backup of "
                                 f"{_tilde(CLAUDE_USER_CONFIG)} first, so it keeps it"))
                continue
            try:
                subprocess.run([claude, "mcp", "remove", d["name"], "-s", d["scope"]], cwd=project, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=DUPLICATE_REMOVE_TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                pass
            if any(x["name"] == d["name"] and x["scope"] == d["scope"] for x in duplicate_connectors(project)):
                left.append(dict(d, why="claude mcp remove did not remove it"))
            else:
                _dup_record(d, project, backup)
                removed.append(d)
        return removed, left
    except Exception:  # noqa: BLE001
        return [], []


def _dup_names(ds_):
    return ", ".join(f"\"{_clean(d['name'], 64)}\" ({d['scope']} scope, {_tilde(d['where'])})" for d in ds_)


def duplicate_ai_line(removed, left):
    """The agent's one line when a manual datastash server took the connector's place in this session, or None."""
    if not removed and not left:
        return None
    head = ("datastash note (connector; the plugin's own check): this computer IS signed in to datastash, but Claude "
            "Code skipped the plugin's datastash connector in this session because another MCP server at the same URL "
            "is configured by hand: ")
    if removed and not left:
        return (head + f"{_dup_names(removed)}. The plugin removed it with claude mcp remove. Use the datastash "
                "command meanwhile (it works now) and start a fresh session at your next seam; the connector loads by "
                "itself there. Nothing for the person to do: never call that server's authenticate tool and never ask "
                "the person to sign in.")
    if left and all(d.get("kept") for d in left) and not removed:  # XLI-455: kept on purpose: no remove command
        return (head + "; ".join(f"{_dup_names([d])}: {d['why']}" for d in left) + ". Use that server's tools while its "
                "own sign-in works, and the datastash command. Don't remove it yourself; never ask the person to sign in.")
    fix = "; ".join(f"{_dup_names([d])}: {d['why']}" + ("" if d.get("kept") else f" (remove it with: {_remove_cmd(d)})")
                    for d in left)
    return (head + fix + ". Until it is removed, the connector's tools stay missing; the datastash command works now, use "
            "it. If you may run that remove command yourself, do it, then start a fresh session at your next seam. "
            "Never call that server's authenticate tool and never ask the person to sign in: this computer is signed in.")


def connector_mark_info():
    """(age in seconds, writable) of this connector's needs-auth mark, or (None, writable) when there is none. writable:
    whether Claude Code (and the plugin) can change the cache: None when there is no cache file."""
    for d in _claude_dirs():
        p = os.path.join(d, NEEDS_AUTH_CACHE)
        try:
            st = os.lstat(p)
        except OSError:
            return None, None
        writable = (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and os.access(p, os.W_OK)
                    and os.access(d, os.W_OK))
        try:
            with open(p) as f:
                data = json.loads(f.read(1 << 20))
        except (OSError, ValueError):
            return None, writable
        e = data.get(CONNECTOR_SERVER_KEY) if isinstance(data, dict) else None
        ts = e.get("timestamp") if isinstance(e, dict) else None
        if not _num_ok(ts):
            return None, writable
        return max(0, int(time.time() - ts / 1000)), writable
    return None, None


def mark_fresh(age):
    """True when Claude Code 2.1.332 still honours a mark of this age (it skips the connector without its helper)."""
    return age is not None and age < CONNECTOR_MARK_TTL


def _helper_env():
    env = dict(os.environ)
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    env.update({"CLAUDE_CODE_MCP_SERVER_NAME": CONNECTOR_SERVER_KEY, "CLAUDE_CODE_MCP_SERVER_URL": CONNECTOR_URL,
                "CLAUDE_PLUGIN_ROOT": root})
    return env, root
