MAIN_PHRASES = ("datastash main", "main datastash", "dds main", "main dds")  # XLI-545: dds and datastash alike
MAIN_REQUEST_SECONDS = 1800  # the person's typed phrase is good for this long to finish the switch-on
SID_RE = r"[A-Za-z0-9][A-Za-z0-9_\-]{0,127}"
MAIN_NOTE = "datastash note (datastash main; information only)"
MAIN_READY = "Your datastash main is ready. Type 'dds main' in any Claude Code session to open it again."
PROC = "/proc"  # XLI-1463: the Linux process table (a test points it at a fake tree)
_CHAINS = {}  # XLI-1463: os.getppid() -> this process's Claude Code chain, walked once


def _proc_start(pid):
    """A process's start time as a stable string (pid reuse never matches), or None."""
    try:
        with open(f"{PROC}/{pid}/stat") as f:
            st = f.read()
        return st[st.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def _ppid_comm(pid):
    """XLI-1463: (parent pid, command name) of a process from PROC/<pid>/stat, no subprocess (the name is the text
    between the first "(" and the last ")", so one holding spaces or ") (" reads whole); else from ps (macOS, or no
    such file); None when neither reads it."""
    if os.path.isdir(f"{PROC}/self"):  # as comp_g_2 _proc_row_full: /proc only where it exists
        try:
            with open(f"{PROC}/{pid}/stat") as f:
                st = f.read()
            return int(st[st.rindex(")") + 2:].split()[1]), st[st.index("(") + 1:st.rindex(")")]
        except (OSError, ValueError, IndexError):
            pass
    try:
        out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout.strip()
        parts = out.split(None, 1)
        return int(parts[0]), parts[1] if len(parts) > 1 else ""
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _claude_chain():
    """Every Claude Code process above this one, nearest first, as [pid, start time]. The nearest is this session's.
    XLI-1463: walked once per parent pid in this process; each call gets its own copy."""
    top = os.getppid()
    if top not in _CHAINS:
        chain, pid = [], top
        for _ in range(32):
            if pid <= 1:
                break
            row = _ppid_comm(pid)
            if row is None:
                break
            if "claude" in os.path.basename(row[1]).lower():
                start = _proc_start(pid)
                if start is not None:
                    chain.append([pid, start])
            pid = row[0]
        _CHAINS[top] = chain
    return [list(x) for x in _CHAINS[top]]


def this_session(inp=None):
    """Who is asking: {"sid": session id or None, "proc": [pid, start] of this session's Claude Code or None, "chain"}.
    A hook passes its input (session_id from Claude Code); a command reads $CLAUDE_CODE_SESSION_ID."""
    sid = (inp or {}).get("session_id") if inp is not None else os.environ.get("CLAUDE_CODE_SESSION_ID")
    sid = sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None
    chain = _claude_chain()
    return {"sid": sid, "proc": chain[0] if chain else None, "chain": chain}


def _main_path(sid):
    return os.path.join(STATE, f"main-session-{sid}.json")


def _request_path(sid):
    return os.path.join(STATE, f"main-request-{sid}.json")


def _used_paths(me):
    """The agent-use marks that apply to this session: its own and every Claude Code session above it."""
    out = [os.path.join(STATE, f"agent-used-{p}-{re.sub(r'[^A-Za-z0-9]', '_', str(t))[:40]}") for p, t in me["chain"]]
    if me["sid"]:
        out.append(os.path.join(STATE, f"agent-used-sid-{me['sid']}"))
    return out


def _same_proc(rec, me):
    return (isinstance(rec, dict) and me["proc"] is not None and rec.get("sid") == me["sid"]
            and rec.get("pid") == me["proc"][0] and rec.get("start") == me["proc"][1])


def is_main_session(me):
    """True when this session is the person's main session: a record for its session id, bound to its own process; or,
    on the computer's sign-in (XLI-625), the person's typed dds main marked this session (main-mark-<sid>.json) and
    this Claude Code process's own session record names the same session (never a session id from the environment
    alone)."""
    if me is None or not me["sid"] or me["proc"] is None:
        return False
    if _same_proc(read_json(_main_path(me["sid"]), None), me):
        return True
    if not (computer_cred() and main_marked(me["sid"])):
        return False
    rec = read_json(_proc_map_path(me["proc"]), None)
    return isinstance(rec, dict) and rec.get("sid") == me["sid"]


def mark_agent_use(me, why):
    """Record that this session touched datastash as an agent: it can never become the person's main session (PM ruling
    11-19: only a fresh session becomes main). The first agent action records it: an agent identity (the session-start
    check or listener for an agent), an agent key used, an inbox read, an agent fetched, linked or named, or a call to the
    datastash connector (PreToolUse hook). Kept for the session's process and its id; never removed while it lives."""
    if me is None or is_main_session(me):
        return
    own = _used_paths(dict(me, chain=me["chain"][:1]))  # this session's own process and id only
    try:
        ensure_dirs()
        for p in own:
            write_private(p, json.dumps({"why": why, "at": int(time.time())}))
    except OSError:
        pass


def main_refusal(me):
    """Why this session can't become the person's main session, or None."""
    if me is None or not me["sid"]:
        return "no Claude Code session id"
    if me["proc"] is None:
        return "not inside a Claude Code session"
    if os.environ.get("DATASTASH_AGENT", "").strip():
        return "it runs as an agent (DATASTASH_AGENT is set)"
    if any(os.path.exists(p) for p in _used_paths(me)):
        return "it has acted as an agent in this session (a datastash agent identity, agent key, inbox or connector use)"
    return None


def is_main_phrase(text):
    if not isinstance(text, str) or len(text) > 64:
        return False
    t = re.sub(r"\s+", " ", text.strip().strip(".!\"'`").strip()).lower()
    return t in MAIN_PHRASES


def main_request_ok(me):
    rec = read_json(_request_path(me["sid"]), None) if me and me["sid"] else None
    return _same_proc(rec, me) and _num_ok(rec.get("at")) and time.time() - rec["at"] <= MAIN_REQUEST_SECONDS


def _drop(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def resolve(project_dir, me=None):
    """(session, warnings): the ONE answer to who a session or command in project_dir is. session is the person's
    config, an agent's config, or None. warnings are one-line notes for the session's AI (ignored links).
    The person's main session (me, see is_main_session) comes first: it is always the person, in any folder."""
    sess, warn = _resolve(project_dir, me)
    if sess is not None and is_person(sess) and me is not None and me.get("sid"):
        sess = dict(sess, slug=f"{PERSON_SLUG}-{me['sid']}")  # this session's own listener and cursor
    return sess, warn
