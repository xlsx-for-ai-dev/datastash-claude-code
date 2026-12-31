import contextvars


def reset_cursor(agent):
    with StateLock(agent["slug"]):
        st = load_state(agent)
        st["cursor"] = None
        st["new"] = []
        st.pop("started", None)
        save_state(agent, st)


def set_flag(agent, name, value):
    with StateLock(agent["slug"]):
        st = load_state(agent)
        if value is None:
            st.pop(name, None)
        else:
            st[name] = value
        save_state(agent, st)


def catch_up(agent, key, budget):
    """Read every change after the saved cursor (no waiting). Returns True when it reached the end."""
    deadline = time.time() + budget
    gone = 0
    while time.time() < deadline:
        cur = load_state(agent).get("cursor")
        try:
            items, nxt, more = fetch_page(agent, key, cur, 0, timeout=max(1, deadline - time.time()))
        except ApiError as e:
            if e.status == 410 and gone < GONE_LIMIT:
                gone += 1
                reset_cursor(agent)
                continue
            raise
        gone = 0
        applied, _, _ = apply_page(agent, cur, items, nxt, more)
        if applied and not more:
            return True
        if not applied or not items:
            # Another process moved the cursor (or "more" came with an empty page): pause before reading again, as the
            # listener does, so a race never spins.
            time.sleep(max(0.0, min(random.uniform(0.2, 1.0), deadline - time.time())))
    return False


# ------------------------------------------------------------------ hook input

_HOOK_RAW = [None, None]  # XLI-506: [the hook input main() read first (taken once), the same text kept for a listener's switch]


_HOOK_CALL = contextvars.ContextVar("datastash_hook_call", default=None)  # XLI-1488 3a: the hook server's per-call input


def hook_input():
    try:
        call = _HOOK_CALL.get()
        if call is not None:  # XLI-1488 3a: a call the hook server runs: its own input first; stdin only when unset
            v = json.loads(call["raw"]) if call["raw"].strip() else {}
            return v if isinstance(v, dict) else {}
        if _HOOK_RAW[0] is not None:  # XLI-506: main() read it to choose the version; later calls see an empty stdin
            raw, _HOOK_RAW[0] = _HOOK_RAW[0], ""
            v = json.loads(raw) if raw.strip() else {}
            return v if isinstance(v, dict) else {}
        if sys.stdin.isatty():
            return {}
        raw = sys.stdin.read()
        v = json.loads(raw) if raw.strip() else {}
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def project_of(inp):
    """The session's project folder. XLI-509 D4: a session in a worktree (git's, or .claude/worktrees/NAME) is its parent
    repo's session, so it uses that repo's agent (or none) and never sets one up of its own. XLI-669: the folder is
    session_here (the session's pinned start folder)."""
    return _repo_project(session_here(inp))


def _repo_project(here):
    """project_of's worktree rule on one folder."""
    try:
        top, parent = worktree_split(here)
        if parent is None or worktree_has_agent(here, top):
            return here  # XLI-509 r2 (M1): a worktree with an agent of its own keeps it (its identity, inbox and status)
        return parent
    except Exception:  # noqa: BLE001
        return here
