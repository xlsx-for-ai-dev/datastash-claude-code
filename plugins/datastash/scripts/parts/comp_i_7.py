def _last_names_path():
    """1.0.16: the uninstall's non-secret record of the names it removed (name, its folders, the sessions it ran in), so a
    later /datastash:install here brings the same name back. Beside the plugin's folder (that folder goes on the last
    uninstall), mode 600; no key, id or token is ever in it."""
    return CONF.rstrip("/") + "-last-names.json"


LAST_NAMES_MAX = 50


def _remember_name(s, c):
    try:
        name = plain_agent_name(c.get("name") or s, 64) if isinstance(c, dict) else ""
        if not name:
            return
        sids = []
        try:
            for f in os.listdir(STATE):
                m = re.fullmatch(r"session-agent-(" + SID_RE + r")\.json", f)
                rec = read_json(_session_agent_path(m.group(1)), None) if m else None
                if isinstance(rec, dict) and rec.get("slug") == s:
                    sids.append(m.group(1))
        except OSError:
            pass
        folders = [os.path.realpath(p) for p in (c.get("projects") or []) if isinstance(p, str)][:20]
        old = read_json(_last_names_path(), {})
        rows = [r for r in (old.get("names") if isinstance(old, dict) else None) or []
                if isinstance(r, dict) and r.get("name") != name]
        rows = ([{"name": name, "folders": folders, "sids": sids[-20:], "at": int(time.time())}] + rows)[:LAST_NAMES_MAX]
        p = _last_names_path()
        tmp = f"{p}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"names": rows}))
        os.replace(tmp, p)
    except Exception as e:  # noqa: BLE001  never in the uninstall's way
        log("uninstall", f"last name: {type(e).__name__}")


def last_name(here, me):
    """1.0.16: the name this session had before an uninstall, else the last one this folder had; None when neither."""
    rows = read_json(_last_names_path(), {})
    rows = [r for r in (rows.get("names") if isinstance(rows, dict) else None) or [] if isinstance(r, dict)]
    sid = (me or {}).get("sid")
    rp = os.path.realpath(here) if here else None
    for test in ((lambda r: sid and sid in (r.get("sids") or [])), (lambda r: rp and rp in (r.get("folders") or []))):
        for r in rows:
            n = plain_agent_name(r.get("name"), 64)
            if n and test(r) and not name_reserved(n):
                return n
    return None


def user_name():
    """1.0.16: this computer's user name made plain (how a home-folder agent is named), "" when none."""
    try:
        import getpass
        u = getpass.getuser()
    except Exception:  # noqa: BLE001
        u = ""
    return plain_agent_name(u) or plain_agent_name(os.path.basename(HOME.rstrip("/")))


def _drop_session_agents(s):
    """Uninstall: every state/session-agent-<sid>.json that names agent `s` (fixed file names; the slug read from each)."""
    try:
        names = os.listdir(STATE)
    except OSError:
        return
    for f in names:
        m = re.fullmatch(r"session-agent-(" + SID_RE + r")\.json", f)
        if m:
            rec = read_json(_session_agent_path(m.group(1)), None)
            if not isinstance(rec, dict) or rec.get("slug") == s:
                _drop(_session_agent_path(m.group(1)))


def _session_name(inp):
    """The name Claude Code gives this session's own agent (`claude --agent NAME`: the hook input's agent_type, never a
    subagent's), made plain as a folder name is; None when there is none."""
    if not isinstance(inp, dict) or inp.get("agent_id") is not None or not isinstance(inp.get("agent_type"), str):
        return None
    n = _folder_name(inp["agent_type"])
    return None if not n or n.lower() in ("agent", "general-purpose", "default") else n
