# XLI-936 d1: the file map's gate and push. Functions only, called by nobody yet (d2 puts them in the worker, inside the
# cache's lock, on the dict it loaded). What it sends: per repo cache, the keys with unsent touches as {"inc": n} rows to the
# one "File map" tab of the account's agent workbook (repo id, repo-relative path of a tracked file, counts, last seen, a random
# box id, the freshness field: the git blob hash that filemap_stamp (XLI-936 d0) set for the file, or blank), on the folder agent's
# credential only. Never file contents, never an untracked, denied or private path, and nothing is ever printed. Other parts' names are used only inside functions (run time), never at load time.
FILEMAP_SYNC_ROWS = 0  # env DATASTASH_FILEMAP_SYNC_ROWS (read at call time): 0 sends every key, N > 0 the top N by score
FM_SYNC_BATCH = 500
FM_SYNC_TIMEOUT = 20
FM_TAB = "File map"
FM_REFUSALS = ("free_over_limit", "row_limit", "dev_payment_needed")


def _fms_path():
    return os.path.join(STATE, "filemap-sync.json")


def _fms_read():
    """The stop mark {"stopped", "version"} and the workbook memo {"wb": {send_as: [workbook_id, at]}}."""
    d = read_json(_fms_path(), {})
    return d if isinstance(d, dict) else {}


def filemap_box_id():
    """"box-" + 12 hex, made once from os.urandom (16 hex kept in STATE/filemap-box-id, mode 600); a fresh STATE makes a new one."""
    path = os.path.join(STATE, "filemap-box-id")
    try:
        with open(path) as f:
            v = f.read().strip()
        if re.fullmatch(r"[0-9a-f]{16}", v):
            return "box-" + v[:12]
    except OSError:
        pass
    v = os.urandom(8).hex()
    ensure_dirs()
    write_private(path, v + "\n")
    return "box-" + v[:12]


def filemap_sync_gate(d):
    """(call, workbook_id) when every clause holds on the loaded cache dict d, else None. Local clauses first (no network), then
    the workbook, then one GET of the tab. Never raises."""
    try:
        if not computer_cred():
            return None
        sa = d.get("send_as")
        if not (isinstance(sa, str) and os.path.isabs(sa)):
            return None
        if main_root(sa) is not None or is_off(sa) or is_private(sa):
            return None
        repo = d.get("repo")
        if not isinstance(repo, str) or not repo or repo.startswith("local/"):
            return None
        roots = d.get("roots") or {}
        if not roots:
            return None
        if not consent_for(max(roots, key=lambda r: roots[r] or 0)):
            return None
        st = _fms_read()
        if st.get("stopped") and st.get("version") == PLUGIN_VERSION:
            return None
        call = FolderCall(folder_key(sa))
        memo = st.get("wb") if isinstance(st.get("wb"), dict) else {}
        e, now = memo.get(sa), time.time()
        if isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and now - e[1] < 86400:
            wb = e[0]
        else:
            wb = computer_workbook(call, timeout=FM_SYNC_TIMEOUT)
            if not wb:
                return None
            memo[sa] = [wb, now]
            st["wb"] = memo
            write_private(_fms_path(), json.dumps(st))
        query = urllib.parse.urlencode({"workbook_id": wb, "tab": FM_TAB, "limit": 1})
        api_json("GET", ROWS_PATH + "?" + query, call, timeout=FM_SYNC_TIMEOUT)  # 404 or 403 raises: no tab, no push
        return call, wb
    except Exception:  # noqa: BLE001
        return None


def _fm_stop(code):
    st = _fms_read()
    st.update({"stopped": code, "version": PLUGIN_VERSION})
    write_private(_fms_path(), json.dumps(st))


def _fm_refusal(body):
    """The refusal code in an ApiError body or a refused row_results entry (keys "error", "code", "reason"), else None."""
    if isinstance(body, dict):
        for k in ("error", "code", "reason"):
            if body.get(k) in FM_REFUSALS:
                return body[k]
    return None


def _fm_open_below(root, key):
    """XLI-942: an fd of root/key opened with no symlink hop below the root, else None (the key is then stamped blank). The root
    itself (and everything above it) may be a symlink and is opened following links; every component below it is opened with
    O_NOFOLLOW through the parent's fd, so the file is reached by that one walk and no path is resolved twice. Where the platform
    has no dir_fd, O_DIRECTORY or O_NOFOLLOW (Windows): an lstat of each prefix (a link or a reparse point blanks) and a no-follow
    open, and no hash at all when O_NOFOLLOW is missing. An empty, "." or ".." part is blank. Any OSError on the way is blank."""
    parts = key.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    nofollow, cloexec = getattr(os, "O_NOFOLLOW", 0), getattr(os, "O_CLOEXEC", 0)
    last = os.O_RDONLY | nofollow | cloexec | getattr(os, "O_NONBLOCK", 0)
    try:
        if os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and nofollow:
            here = os.open(root, os.O_RDONLY | os.O_DIRECTORY | cloexec)  # follows links
            try:
                for p in parts[:-1]:
                    nxt = os.open(p, os.O_RDONLY | os.O_DIRECTORY | nofollow | cloexec, dir_fd=here)
                    os.close(here)
                    here = nxt
                return os.open(parts[-1], last, dir_fd=here)
            finally:
                os.close(here)
        if not nofollow:
            return None
        cur = root
        for p in parts:
            cur = os.path.join(cur, p)
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:  # symlink, junction or other reparse point
                return None
        return os.open(cur, last)
    except (OSError, ValueError):
        return None


def filemap_stamp(cache_path, d):
    """XLI-936 d0: set d["sha"][key] = [git blob hash of the file's bytes, e[2]] for each key with unsent touches whose newest read
    (e[2]) is later than its stored time, when the file is allowed, not a symlink and was not modified after that read; else
    ["", e[2]] (blank = stale). Other keys keep their stamp, keys not in d["paths"] are dropped, a malformed map becomes {}. No
    network, no gate; the worker calls it inside the lock on the dict it loaded (the round's save keeps it). One bad key never
    stops the rest. Only a hash leaves the file's bytes, never the bytes."""
    paths = d["paths"]
    old = d.get("sha") if isinstance(d.get("sha"), dict) else {}
    new = {k: v for k, v in old.items() if k in paths and isinstance(v, list) and len(v) == 2}
    root, form = _fm_newest_root(d), None
    for k, e in paths.items():
        try:
            if not (isinstance(e, list) and len(e) == 4 and isinstance(k, str)):
                continue
            _n, unsent, seen, gone = e
            if gone or isinstance(unsent, bool) or not isinstance(unsent, (int, float)) or unsent <= 0:
                continue
            if isinstance(seen, bool) or not isinstance(seen, (int, float)):
                continue
            had = new.get(k)
            if isinstance(had, list) and isinstance(had[1], (int, float)) and not isinstance(had[1], bool) and seen <= had[1]:
                continue
            h = ""
            f = os.path.join(root, k) if root and not os.path.isabs(k) and ".." not in k.split("/") else None
            fd = _fm_open_below(root, k) if f and _fm_ok(f, root) else None  # XLI-942: None = blank, also across a symlinked dir
            if fd is not None:
                try:
                    if form is None:
                        form = "sha256" if _git(root, "rev-parse", "--show-object-format").strip() == "sha256" else "sha1"
                    st = os.fstat(fd)
                    if stat.S_ISREG(st.st_mode) and st.st_mtime <= seen:  # unchanged since the read: its bytes are the bytes read
                        with os.fdopen(fd, "rb", closefd=False) as fh:
                            data = fh.read(FM_BLOB_MAX + 1)
                        if len(data) <= FM_BLOB_MAX:
                            h = filemap_blob(data, form)
                finally:
                    os.close(fd)
            new[k] = [h, seen]
        except Exception:  # noqa: BLE001  (one odd key never blanks the round)
            new.pop(k, None)
    d["sha"] = new
    return None


def filemap_push(cache_path, d, call, workbook_id):
    """Send the unsent counts of tracked, allowed keys, 500 rows a call; after each call subtract only what a written row sent,
    then save. A failed call or row changes nothing; a refusal code writes the stop mark and stops. Does not take the lock itself:
    the worker (d2) calls it inside _FileMapLock, on the dict it loaded."""
    paths = d["paths"]
    roots = {r: t for r, t in (d.get("roots") or {}).items() if os.path.isdir(r)}
    if not roots:
        return None
    root = max(roots, key=lambda r: roots[r] or 0)
    tracked = set(x for x in _git(root, "ls-files", "-z").split("\0") if x)
    if not tracked:
        return None
    keys = [k for k, e in paths.items() if isinstance(e, list) and len(e) == 4 and e[1] > 0 and k in tracked
            and _fm_ok(os.path.join(root, k), root)]
    now = time.time()
    try:
        n = int(os.environ.get("DATASTASH_FILEMAP_SYNC_ROWS") or FILEMAP_SYNC_ROWS or 0)
    except ValueError:
        n = 0
    if n > 0:  # score: log2(1 + count) - age in days
        keys.sort(key=lambda k: -(math.log2(1 + paths[k][0] + paths[k][1]) - (now - (paths[k][2] or now)) / 86400))
        keys = keys[:n]
    box = filemap_box_id()
    shas = d.get("sha") if isinstance(d.get("sha"), dict) else {}
    for i in range(0, len(keys), FM_SYNC_BATCH):
        chunk, sent, rows = keys[i:i + FM_SYNC_BATCH], {}, []
        for k in chunk:
            e, s = paths[k], shas.get(k)
            sent[k] = e[1]
            rows.append({"key": f"{d['repo']}|{k}|{box}", "repo": d["repo"], "path": k, "kind": "touch", "agent": box,
                         "sha": s[0] if isinstance(s, list) and s and isinstance(s[0], str) else "",
                         "count": {"inc": e[1]}, "last_seen": {"max": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(e[2]))}})
        body = {"workbook_id": workbook_id, "tab": FM_TAB, "key": "key", "rows": rows}
        try:
            got = api_json("POST", ROWS_PATH, call, body=body, timeout=FM_SYNC_TIMEOUT)
        except ApiError as ex:
            code = _fm_refusal(ex.body)
            if code:
                _fm_stop(code)
            return None
        except Exception:  # noqa: BLE001
            return None
        results = [r for r in ((got or {}).get("row_results") or []) if isinstance(r, dict)]
        by = {r.get("index"): r for r in results}
        refused = [_fm_refusal(r) for r in results if r.get("outcome") == "refused"]
        for j, k in enumerate(chunk):
            if (by.get(j) or {}).get("outcome") in ("inserted", "updated", "unchanged"):
                paths[k][1] -= sent[k]
                paths[k][0] += sent[k]
        _fmf_save(cache_path, d)
        code = next((c for c in refused if c), None)
        if code:
            _fm_stop(code)
            return None
    return None
