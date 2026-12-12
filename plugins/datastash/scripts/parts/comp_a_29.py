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


# XLI-943: why a repo is not shared. A closed gate leaves d["gate"] = [code, time] (fixed codes, no free text) on the dict the
# worker already saves; a passing gate removes it. `datastash status` shows only counts of these codes (filemap_status_line).
FM_GATE_CODES = ("no_credential", "no_folder", "main_folder", "off", "private", "local_repo", "no_roots", "not_linked", "stopped",
                 "no_workbook", "no_tab", "error")
FM_GATE_FRESH_S = 7 * 86400
# The owner may reword the line: this text and the part after it (shown only when some repo is not shared) are all of it.
FM_STATUS_FMT = "File map sharing: {shared} repos shared, {not_shared} not shared"
FM_STATUS_WHY = " ({why})"


def _fm_gate_no(d, code):
    """Record why the gate is closed on the cache dict (never raises) and answer None."""
    try:
        d["gate"] = [code, time.time()]
    except Exception:  # noqa: BLE001
        pass
    return None


def filemap_sync_gate(d):
    """(call, workbook_id) when every clause holds on the loaded cache dict d, else None. Local clauses first (no network), then
    the workbook, then one GET of the tab. Never raises. A closed gate leaves d["gate"] = [code, time] (XLI-943); a passing one
    removes it."""
    try:
        if not computer_cred():
            return _fm_gate_no(d, "no_credential")
        sa = d.get("send_as")
        if not (isinstance(sa, str) and os.path.isabs(sa)):
            return _fm_gate_no(d, "no_folder")
        if main_root(sa) is not None:
            return _fm_gate_no(d, "main_folder")
        if is_off(sa):
            return _fm_gate_no(d, "off")
        if is_private(sa):
            return _fm_gate_no(d, "private")
        repo = d.get("repo")
        if not isinstance(repo, str) or not repo or repo.startswith("local/"):
            return _fm_gate_no(d, "local_repo")
        roots = d.get("roots") or {}
        if not roots:
            return _fm_gate_no(d, "no_roots")
        if not consent_for(max(roots, key=lambda r: roots[r] or 0)):
            return _fm_gate_no(d, "not_linked")
        st = _fms_read()
        if st.get("stopped") and st.get("version") == PLUGIN_VERSION:
            return _fm_gate_no(d, "stopped_" + st["stopped"] if st["stopped"] in FM_REFUSALS else "stopped")
        call = FolderCall(folder_key(sa))
        memo = st.get("wb") if isinstance(st.get("wb"), dict) else {}
        e, now = memo.get(sa), time.time()
        if isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and now - e[1] < 86400:
            wb = e[0]
        else:
            try:
                wb = computer_workbook(call, timeout=FM_SYNC_TIMEOUT)
            except Exception:  # noqa: BLE001
                return _fm_gate_no(d, "no_workbook")
            if not wb:
                return _fm_gate_no(d, "no_workbook")
            memo[sa] = [wb, now]
            st["wb"] = memo
            write_private(_fms_path(), json.dumps(st))  # a failed save falls to the outer except: still None
        query = urllib.parse.urlencode({"workbook_id": wb, "tab": FM_TAB, "limit": 1})
        try:
            api_json("GET", ROWS_PATH + "?" + query, call, timeout=FM_SYNC_TIMEOUT)  # 404 or 403 raises: no tab, no push
        except Exception:  # noqa: BLE001
            return _fm_gate_no(d, "no_tab")
        d.pop("gate", None)
        return call, wb
    except Exception:  # noqa: BLE001
        return _fm_gate_no(d, "error")


def filemap_status_line():
    """XLI-943: the one line `datastash status` shows about the file map, or "" when STATE holds no repo cache. Counts and fixed
    codes only (never a path, repo or folder name). Local reads only: no network, no git, writes nothing. A corrupt cache is
    skipped; a gate older than 7 days or with a time that is not a number is not counted; a code outside the fixed list counts
    as "error"."""
    try:
        names = sorted(n for n in os.listdir(STATE) if n.startswith("filemap-repo-") and n.endswith(".json"))
    except OSError:
        return ""
    if not names:
        return ""
    shared, why, now = 0, {}, time.time()
    for n in names:
        try:
            d = read_json(os.path.join(STATE, n), None)
            if not isinstance(d, dict):
                continue
            g = d.get("gate")
            if g is None:
                if d.get("synced_at"):
                    shared += 1
                continue
            if not (isinstance(g, list) and len(g) == 2 and isinstance(g[0], str)):
                continue
            if isinstance(g[1], bool) or not isinstance(g[1], (int, float)) or now - g[1] >= FM_GATE_FRESH_S:
                continue
            code = g[0]
            if code not in FM_GATE_CODES and not (code.startswith("stopped_") and code[8:] in FM_REFUSALS):
                code = "error"
            why[code] = why.get(code, 0) + 1
        except Exception:  # noqa: BLE001  (one odd cache never breaks the line)
            continue
    line = FM_STATUS_FMT.format(shared=shared, not_shared=sum(why.values()))
    if why:
        line += FM_STATUS_WHY.format(why=", ".join(f"{c} {k}" for c, k in sorted(why.items(), key=lambda kv: (-kv[1], kv[0]))))
    return line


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
            if f and _fm_ok(f, root) and not os.path.islink(f):
                if form is None:
                    form = "sha256" if _git(root, "rev-parse", "--show-object-format").strip() == "sha256" else "sha1"
                fd = os.open(f, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                try:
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
