# XLI-932b1: the file map's recorder. PostToolUse notes which files a session touched, a line per path in a journal per unit
# (a repo root or a start folder); the Agent/Task PreToolUse keeps a small brief record (card and named paths, never the
# prompt). Paths only, never contents; a secret path is never recorded; no git process; fails silent (the caller wraps it).
# Other parts' names are used only inside functions (run time), never at load time.
FM_ACTIONS = {"Read": "r", "Grep": "r", "Glob": "r", "Edit": "e", "Write": "e", "MultiEdit": "e", "NotebookEdit": "e", "Bash": "b"}
FM_SECRET_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", ".password-store"}
FM_SECRET_NAMES = {".pgpass", ".netrc"}
FM_KEY_NAME = re.compile(r"(^|[._-])(api[._-]?)?keys?([._-]|$)")
FM_PATH_TOKEN = re.compile(r"~?/[\w.@+-]+(?:/[\w.@+-]+)+")
FM_JOURNAL_MAX = 1 << 20
FM_TID = re.compile(r"[A-Za-z0-9_\-]{1,128}")


def filemap_denied(path, cwd):
    """True means this path is never recorded, folded, served, pushed or taken from a pull. Any doubt (a deny function that
    raises, a path that is not text) counts as refused."""
    try:
        synthetic = {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": path}, "cwd": cwd}
        try:
            hit = _secret_tool_deny(synthetic, strict=True)  # the hook's own secret-file guards, failing closed
        except TypeError:  # a stand-in helper that takes no strict flag
            hit = _secret_tool_deny(synthetic)
        if hit is not None:
            return True
        if map_skip(path) or _fp_own_file(path):
            return True
        parts = [p.lower() for p in path.split("/")]
        base = parts[-1]
        return (any(p in FM_SECRET_DIRS or p == "keys" for p in parts[:-1]) or base in FM_SECRET_NAMES or "token" in base or "credential" in base
                or path.lower().endswith("/gh/hosts.yml") or base.startswith(".env") or base.endswith(".env")
                or FM_KEY_NAME.search(base) is not None)
    except Exception:  # noqa: BLE001  (fails closed)
        return True


def _fm_root(path, memo):
    """The nearest ancestor holding .git (a folder or a file), by existence only; at most 64 levels; None when none."""
    d, seen = os.path.dirname(path), []
    for _ in range(64):
        if d in memo:
            root = memo[d]
            break
        seen.append(d)
        if os.path.exists(os.path.join(d, ".git")):
            root = d
            break
        up = os.path.dirname(d)
        if up == d:
            root = None
            break
        d = up
    else:
        root = None
    for s in seen:
        memo[s] = root
    return root


def _fm_candidates(name, ti, cwd):
    """The existing files one finished tool call touched, as realpaths (existence checked, at most 8 from a command)."""
    if name == "Bash":
        try:
            words = shlex.split(str(ti.get("command") or "")[:4000])
        except ValueError:
            return []
        words = [w for w in words if "/" in w or os.path.splitext(w)[1]][:8]
    else:
        words = [ti.get("notebook_path") if name == "NotebookEdit" else ti.get("path" if name in ("Grep", "Glob") else "file_path")]
    out = []
    for w in words:
        if isinstance(w, str) and w and "\0" not in w:
            p = os.path.join(cwd, os.path.expanduser(w))
            if os.path.isfile(p) and os.path.realpath(p) not in out:
                out.append(os.path.realpath(p))
    return out


def _fm_unit(path, sid, cwd, memo, start):
    root = _fm_root(path, memo)
    if root is not None:
        return "r-" + hashlib.sha256(root.encode("utf-8", "replace")).hexdigest()[:20]
    if "folder" not in start:
        rec = _start_rec(sid)
        start["folder"] = rec["folder"] if rec else os.path.realpath(cwd)
    return "p-" + hashlib.sha256(start["folder"].encode("utf-8", "replace")).hexdigest()[:20]


def _fm_append(unit, line):
    p = os.path.join(STATE, f"filemap-journal-{unit}.jsonl")
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if os.fstat(fd).st_size <= FM_JOURNAL_MAX:
            os.write(fd, (json.dumps(line, separators=(",", ":")) + "\n").encode("utf-8", "replace"))
    finally:
        os.close(fd)


def _fm_brief(inp, ti, cwd):
    tid = inp.get("tool_use_id")
    if not (isinstance(tid, str) and FM_TID.fullmatch(tid)) or off_here(inp) or private_here(inp):
        return
    prompt = ti.get("prompt") if isinstance(ti.get("prompt"), str) else ""
    desc = ti.get("description") if isinstance(ti.get("description"), str) else ""
    named = []
    for tok in FM_PATH_TOKEN.findall(prompt[:8000])[:40]:
        p = os.path.abspath(os.path.expanduser(tok))
        if p not in named and not filemap_denied(p, cwd) and not filemap_denied(os.path.realpath(p), cwd):
            named.append(p)
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    write_private(os.path.join(STATE, f"filemap-brief-{tid}.json"),
                  json.dumps({"card": tpc_card(desc) or tpc_card(prompt[:400]), "named": named[:20], "at": time.time()}))


def filemap_note(inp):
    """The recorder hook: PostToolUse of a file tool or Bash -> journal lines; PreToolUse of Agent/Task -> the brief record.
    Prints nothing. Never in the person's main session (paths), nor in an off or private folder."""
    if not isinstance(inp, dict) or not isinstance(inp.get("tool_input"), dict):
        return
    event, name, sid, ti = inp.get("hook_event_name"), inp.get("tool_name"), inp.get("session_id"), inp["tool_input"]
    cwd = inp.get("cwd") if isinstance(inp.get("cwd"), str) and os.path.isabs(inp["cwd"]) else os.getcwd()
    if event == "PreToolUse" and name in ("Agent", "Task"):
        return _fm_brief(inp, ti, cwd)  # the person's main session spawns helpers too (D3.1), so no main check here
    if event != "PostToolUse" or name not in FM_ACTIONS or not (isinstance(sid, str) and re.fullmatch(SID_RE, sid)):
        return
    if os.path.exists(_main_path(sid)) or off_here(inp) or private_here(inp):
        return
    agent = inp.get("agent_id") if isinstance(inp.get("agent_id"), str) else ""
    memo, start = {}, {}
    for p in _fm_candidates(name, ti, cwd):
        if filemap_denied(p, cwd):
            continue
        try:
            _fm_append(_fm_unit(p, sid, cwd, memo, start), {"t": time.time(), "a": agent, "p": p, "k": FM_ACTIONS[name], "s": sid})
        except OSError:
            pass
