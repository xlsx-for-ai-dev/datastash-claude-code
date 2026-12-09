def _map_share(agent, key, root, tab, m):
    """The tab's maker shares it (read and write) with the other agents on this project, each once."""
    done = set(m.get("shared_with") or [])
    new = [n for n in _map_share_targets(agent, root, m["repo"]) if n not in done]
    if not new:
        return
    try:
        _map_tool(key, "ledger_agent_workbook", {"action": "share", "workbook_id": agent["workbook_id"], "tab": tab,
                                                 "agents": new, "access": "write"})
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        log(agent["slug"], f"map: share not made ({type(e).__name__})")  # not the maker, or an agent gone: next time
        return
    m["shared_with"] = sorted(done | set(new))


def map_refresh(agent, folder, key, upload=True):
    """Bring this folder's project map up to HEAD. Answers "none" (not a git folder), "busy" (another refresh runs),
    "fresh" (nothing to do), "tab" (taken from the shared tab, no mapping), "built" (mapped here) or "shared" (an
    earlier map of this HEAD sent now)."""
    root = map_root(folder)
    if root is None:
        return "none"
    head = _git(root, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40,64}", head):
        return "none"
    share = bool(key) and isinstance(agent, dict) and bool(agent.get("workbook_id")) and not is_person(agent) \
        and not agent.get("via") and consent_for(root) and shares_from(agent)  # XLI-328 card 3: private maps locally
    net = (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError)
    with _MapLock(root) as got:
        if not got:
            return "busy"
        loc = map_read_local(root)
        if loc and loc.get("sha") == head and (loc.get("shared") or not share or not upload):
            return "fresh"
        repo = (loc or {}).get("repo") or map_repo_name(root)
        tab_name, tab = map_tab_name(repo), None
        if share:
            try:
                tab = map_read_tab(agent, key, tab_name)
            except net as e:
                log(agent["slug"], f"map: tab not read ({type(e).__name__})")
            meta = (tab or {}).get(MAP_META_KEY)
            if isinstance(meta, dict) and meta.get("sha") == head:
                entries = [x for x in (_map_entry_of(c) for k, c in tab.items() if k != MAP_META_KEY) if x]
                _map_save_local(root, {"repo": repo, "root": root, "sha": head, "built_at": time.time(), "shared": True,
                                       "source": "tab", "entries": entries})
                return "tab"
        if loc and loc.get("sha") == head:
            m, how = loc, "shared"
        else:
            m, how = map_build(root, head), "built"
            m["shared"] = False
            m["shared_with"] = list((loc or {}).get("shared_with") or [])  # the tab's shares stay as they were
            _map_save_local(root, m)
        if share and upload and tab is not None:
            try:
                sent, gone = map_upload(agent, key, tab_name, m["entries"], tab, head)
                m["shared"] = True
                _map_share(agent, key, root, tab_name, m)
                _map_save_local(root, m)
                log(agent["slug"], f"map: {repo} at {head[:8]}: {len(m['entries'])} entries, {sent} sent, {gone} removed")
            except net as e:
                log(agent["slug"], f"map: not sent ({type(e).__name__})")
        return how


def map_refresher(agent, live, stop):
    """The listener's map thread: each linked folder, about every MAP_REFRESH_SECONDS (a HEAD that did not move costs
    one git call). Every error is caught here: it can never stop or slow the listener."""
    while True:
        try:
            key = live.get("key") if live is not None else None
            for f in agent.get("projects") or []:
                if isinstance(f, str):
                    how = map_refresh(agent, f, key)
                    if how in ("built", "tab"):
                        log(agent["slug"], f"map: {_project_name(f)} {how}")
        except Exception as e:  # noqa: BLE001
            log(agent["slug"], f"map: {type(e).__name__}")
        if stop.wait(MAP_REFRESH_SECONDS * random.uniform(0.9, 1.1)):
            return


def start_map_refresher(agent, live, stop=None):
    if MAP_REFRESH_SECONDS <= 0 or is_person(agent) or agent.get("via"):
        return None
    stop = stop if stop is not None else threading.Event()
    try:
        threading.Thread(target=map_refresher, args=(agent, live, stop), daemon=True, name="datastash-map").start()
    except Exception:  # noqa: BLE001
        return None
    return stop


def _map_find_root(here):
    """The git folder this folder is in, found from its .git without starting git (fast), or None."""
    d = os.path.realpath(here)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _map_head_fast(root):
    """HEAD's sha read from the .git folder itself (no git process), or None."""
    try:
        g = os.path.join(root, ".git")
        if os.path.isfile(g):
            with open(g) as f:
                g = os.path.join(root, f.read().split("gitdir:", 1)[1].strip())
        with open(os.path.join(g, "HEAD")) as f:
            h = f.read().strip()
        if not h.startswith("ref:"):
            return h
        ref = h[4:].strip()
        common = g
        if os.path.isfile(os.path.join(g, "commondir")):
            with open(os.path.join(g, "commondir")) as f:
                common = os.path.normpath(os.path.join(g, f.read().strip()))
        for base in (g, common):
            p = os.path.join(base, ref)
            if os.path.isfile(p):
                with open(p) as f:
                    return f.read().strip()
        with open(os.path.join(common, "packed-refs")) as f:
            for line in f:
                if line.rstrip().endswith(" " + ref):
                    return line.split(" ", 1)[0]
    except (OSError, IndexError):
        return None
    return None


def _map_for_here():
    """(root, map) for the folder this command runs in; maps it now when there is no copy yet (the shared tab first,
    when this folder's agent has a key). (None, None) outside a git folder."""
    root = _map_find_root(os.getcwd())
    if root is None:
        return None, None
    m = map_read_local(root)
    if m is None:
        try:  # mapped in the background (the shared tab first): this command never waits for it
            spawn_detached([sys.executable, os.path.abspath(__file__), "map-refresh"], root)
        except OSError:
            pass
    return root, m
