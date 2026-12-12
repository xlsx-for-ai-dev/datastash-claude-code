# XLI-932b2: the file map's fold, local caches and prune. Functions only: nothing here is called by a hook or a listener yet
# (the worker of card h calls them). A journal (the recorder, comp_a_25) is folded into a cache per repo (keys relative to the
# repo root) or a private cache per start folder (absolute keys); a daily prune marks vanished keys gone, lets a renamed file take
# over the old count and drops long-gone keys. Paths only. Prints nothing, sends nothing, runs no process of its own.
# Other parts' names are used only inside functions (run time), never at load time.
FM_DAY_S = 86400
FM_TAKEOVER_S = 7 * FM_DAY_S
FM_GONE_KEEP_S = 30 * FM_DAY_S
FM_UNIT_RE = re.compile(r"[pr]-[0-9a-f]{20}")
FM_SLUG_RE = re.compile(r"[A-Za-z0-9._-]{1,80}")


def _fmf_load(path):
    """A cache as saved (unknown fields kept), or a fresh one; never raises."""
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = None
    d = d if isinstance(d, dict) else {}
    if not isinstance(d.get("paths"), dict):
        d["paths"] = {}
    if not isinstance(d.get("roots"), dict):
        d["roots"] = {}
    for k in ("repo", "synced_at", "pruned_at", "last_fold", "send_as"):
        d.setdefault(k, None)
    d["v"] = 1
    return d


def _fmf_save(path, d):
    write_private(path, json.dumps(d, separators=(",", ":")))


def _fmf_repo_path(repo_id):
    return os.path.join(STATE, "filemap-repo-" + hashlib.sha256(repo_id.encode("utf-8", "replace")).hexdigest()[:20] + ".json")


def _fmf_slug(folder):
    """The private cache's slug for a start folder (E4): the folder agent's on a computer sign-in, else the agent's, else a hash."""
    try:
        slug = computer_agent(folder)["slug"] if computer_cred() else (agent_for(folder) or {}).get("slug")
    except Exception:  # noqa: BLE001
        slug = None
    if isinstance(slug, str) and FM_SLUG_RE.fullmatch(slug):
        return slug
    return "folder-" + hashlib.sha256(folder.encode("utf-8", "replace")).hexdigest()[:12]


def _fmf_repo_id(root, ctx):
    """The repo id of a root (memo STATE/filemap-roots.json {root: [repo_id, at]}, re-asked after a day)."""
    now, e = time.time(), ctx["ids"].get(root)
    if isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and isinstance(e[1], (int, float)) and now - e[1] < FM_DAY_S:
        return e[0]
    try:
        rid = _fp_repo(root)
    except Exception:  # noqa: BLE001
        rid = None
    if not isinstance(rid, str) or not rid:
        rid = "local/" + (os.path.basename(root.rstrip(os.sep)) or "repo")
    ctx["ids"][root] = [rid, now]
    ctx["dirty"] = True
    return rid


def _fmf_stamp(name):
    tail = name.rsplit(".folding-", 1)[-1]
    return (0, int(tail), name) if tail.isdigit() else (1, 0, name)


def _fmf_fold_file(name, cache, ctx):
    """Fold one .folding file into its caches, save them (the passed one first, with last_fold), then delete the file."""
    path = os.path.join(STATE, name)
    with open(path, errors="replace") as f:
        text = f.read()
    dests = {}

    def dest(p):
        if p not in dests:
            dests[p] = _fmf_load(p)
        return dests[p]
    dest(cache)
    cache_private = os.path.basename(cache).startswith("filemap-private-")
    newest = {}
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        p, t = (rec.get("p"), rec.get("t")) if isinstance(rec, dict) else (None, None)
        if not (isinstance(p, str) and os.path.isabs(p) and "\0" not in p and isinstance(t, (int, float)) and not isinstance(t, bool)):
            continue
        ok = ctx["ok"].get(p)
        if ok is None:  # the full recorder check, once per distinct path per fold
            try:
                ok = bool(_fm_ok(p, os.path.dirname(p)))
            except Exception:  # noqa: BLE001
                ok = False
            ctx["ok"][p] = ok
        if not ok:
            continue
        sid = rec.get("s")
        if sid not in ctx["start"]:
            sr = _start_rec(sid)
            ctx["start"][sid] = sr["folder"] if sr else None
        folder = ctx["start"][sid]
        root = _fm_root(p, ctx["root"])
        repo = None
        if root is not None:
            rid = _fmf_repo_id(root, ctx)
            repo = None if rid.startswith("local/") else rid
        if repo is not None:
            dp = _fmf_repo_path(repo)
            d = dest(dp)
            d["repo"] = repo
            d["roots"][root] = max(t, d["roots"].get(root) or 0)
            key = os.path.relpath(p, root)
        else:
            if folder is None and cache_private:
                dp = cache
            else:
                dp = os.path.join(STATE, "filemap-private-" + _fmf_slug(folder or root or os.path.dirname(p)) + ".json")
            d = dest(dp)
            key = p
        e = d["paths"].get(key)
        if not (isinstance(e, list) and len(e) == 4):
            e = d["paths"][key] = [0, 0, t, None]
        e[1] += 1
        e[2] = max(t, e[2] or 0)
        e[3] = None
        if folder is not None and t >= newest.get(dp, (-1, None))[0]:
            newest[dp] = (t, folder)
    for dp, (t, folder) in newest.items():
        dests[dp]["send_as"] = folder
    order = [cache] + [p for p in dests if p != cache]
    for dp in order:
        dests[dp]["last_fold"] = name
        _fmf_save(dp, dests[dp])
    os.unlink(path)


def filemap_fold(U, cache):
    """Fold unit U's journal into the cache file at the path `cache` (and into any other cache a line belongs to). A leftover
    .folding file named in the cache's last_fold is deleted unread; any other leftover is folded first."""
    if not (isinstance(U, str) and FM_UNIT_RE.fullmatch(U)):
        return
    base = f"filemap-journal-{U}"
    journal, pre = os.path.join(STATE, base + ".jsonl"), base + ".folding-"
    try:
        left = sorted((n for n in os.listdir(STATE) if n.startswith(pre)), key=_fmf_stamp)
    except OSError:
        return
    last, work = _fmf_load(cache)["last_fold"], []
    for n in left:
        if n == last:
            try:
                os.unlink(os.path.join(STATE, n))
            except OSError:
                pass
        else:
            work.append(n)
    if os.path.exists(journal):
        n = pre + str(time.time_ns())
        os.rename(journal, os.path.join(STATE, n))
        work.append(n)
    if not work:
        return
    memo_path = os.path.join(STATE, "filemap-roots.json")
    ids = read_json(memo_path, {})
    ctx = {"ids": ids if isinstance(ids, dict) else {}, "dirty": False, "ok": {}, "root": {}, "start": {}}
    try:
        for n in work:
            _fmf_fold_file(n, cache, ctx)
    finally:
        if ctx["dirty"]:
            try:
                write_private(memo_path, json.dumps(ctx["ids"], separators=(",", ":")))
            except OSError:
                pass


def filemap_prune(cache):
    """Daily upkeep of the cache file at `cache`: a key missing under every recorded root gets gone_at (once); a new key of the same
    basename first seen within 7 days after gone_at takes the old count; gone keys older than 30 days drop."""
    if not os.path.exists(cache):
        return
    d, now = _fmf_load(cache), time.time()
    paths, roots = d["paths"], list(d["roots"])
    for k in [k for k, e in paths.items() if not (isinstance(e, list) and len(e) == 4)]:
        del paths[k]
    for k, e in paths.items():
        here = os.path.exists(k) if os.path.isabs(k) else any(os.path.exists(os.path.join(r, k)) for r in roots)
        if here:
            e[3] = None
        elif not e[3]:
            e[3] = now
    live = {}
    for k, e in paths.items():
        if not e[3]:
            live.setdefault(os.path.basename(k), []).append(k)
    taken = set()
    for k in sorted((k for k, e in paths.items() if e[3]), key=lambda k: paths[k][3]):
        g = paths[k]
        for c in live.get(os.path.basename(k), []):
            if c in taken or c not in paths:
                continue
            if -FM_DAY_S <= paths[c][2] - g[3] <= FM_TAKEOVER_S:
                new = paths[c]
                new[0] += g[0]
                new[1] += g[1]
                new[2] = max(new[2], g[2])
                taken.add(c)
                del paths[k]
                break
    for k in [k for k, e in paths.items() if e[3] and now - e[3] > FM_GONE_KEEP_S]:
        del paths[k]
    d["pruned_at"] = now
    _fmf_save(cache, d)
