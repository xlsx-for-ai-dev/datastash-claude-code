# XLI-936 d2: the file map's pull, own-row prune and reader check. Functions only; the worker (comp_a_26) calls pull and prune
# inside the cache's lock, on the dict it loaded, after d1's push. The pull reads the account's "File map" tab (other boxes' rows
# of the same repo, as counts) into this box's local counts, through the folder agent's credential only; it never takes a denied,
# absolute or ".." path, never changes what this box has not sent yet, and merges the newest row's "sha" (XLI-936 d0). The reader check
# (filemap_fresh) is pure: no git, no network. Other parts' names are used only inside functions (run time), never at load time.
FM_PULL_TIMEOUT = 20
FM_BOX_RE = r"box-[0-9a-f]{12}"
FM_BLOB_MAX = 4 * 1024 * 1024


def _fm_newest_root(d):
    roots = {r: t for r, t in (d.get("roots") or {}).items() if os.path.isdir(r)}
    return max(roots, key=lambda r: roots[r] or 0) if roots else None


def _fm_state_path(d):
    return os.path.join(STATE, "filemap-sync-" + hashlib.sha256(d["repo"].encode()).hexdigest()[:20] + ".json")


def _fm_state_load(d):
    st = read_json(_fm_state_path(d), {})
    if not isinstance(st, dict):
        st = {}
    if not isinstance(st.get("rows"), dict):
        st["rows"] = {}
    return st


def _fm_epoch(text):
    import calendar
    return calendar.timegm(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S"))


def _fm_row(c, d, root):
    """[path, box, count, last_seen_epoch, sha] for a live row that passes every check, else None. sha is the row's "sha" cell when
    it is a string of 40 or 64 lowercase hex, else "" (a blank, absent or odd cell)."""
    if c.get("kind") != "touch" or c.get("repo") != d["repo"]:
        return None
    p, box = c.get("path"), c.get("agent")
    if not isinstance(p, str) or not p or os.path.isabs(p) or "\0" in p or ".." in p.split("/"):
        return None
    if not (isinstance(box, str) and re.fullmatch(FM_BOX_RE, box)):
        return None
    if filemap_denied(os.path.join(root, p), root):
        return None
    sha = c.get("sha")
    sha = sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha) else ""
    return [p, box, int(c.get("count")), _fm_epoch(c.get("last_seen")), sha]


def filemap_pull(cache_path, d, call, workbook_id):
    """Read the File map tab from the saved cursor, page by page; per path, e[0] = the sum of every box's row counts and e[2] = the
    later last_seen; a path new here is [sum, 0, last_seen, None]; unsent and gone are never touched. Saves cache and state after
    each page. A failed read raises (the worker counts it)."""
    root = _fm_newest_root(d)
    if root is None:
        return None
    st = _fm_state_load(d)
    rows = st["rows"]
    while True:
        q = {"workbook_id": workbook_id, "tab": FM_TAB, "limit": MAP_PAGE}
        if st.get("cursor"):
            q["after"] = st["cursor"]
        got = api_json("GET", ROWS_PATH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote), call,
                       timeout=FM_PULL_TIMEOUT)
        for r in (got or {}).get("rows") or []:
            if not isinstance(r, dict):
                continue
            rid = r.get("row_id")
            if isinstance(rid, bool) or not isinstance(rid, (str, int)):
                continue
            rid = str(rid)
            rows.pop(rid, None)
            if r.get("deleted") or not isinstance(r.get("cells"), dict):
                continue
            try:
                kept = _fm_row(r["cells"], d, root)
            except Exception:  # noqa: BLE001  (a bad row never stops the others)
                continue
            if kept and kept[2] >= 0:
                rows[rid] = kept
        total, newest = {}, {}
        for v in rows.values():  # a state row has 5 elements, an old one 4 (sha "")
            if not (isinstance(v, list) and len(v) in (4, 5)):
                continue
            p, n, seen, sha = v[0], v[2], v[3], v[4] if len(v) == 5 else ""
            s, m = total.get(p, (0, 0))
            total[p] = (s + n, max(m, seen))
            if p not in newest or seen >= newest[p][0]:  # the greatest last_seen; a tie goes to the later row
                newest[p] = (seen, sha)
        shas = d.get("sha") if isinstance(d.get("sha"), dict) else {}
        for p, (s, m) in total.items():
            e = d["paths"].get(p)
            if e is None:
                d["paths"][p] = [s, 0, m, None]
            else:
                e[0] = s
                e[2] = max(e[2], m)
            had = shas.get(p)
            t = had[1] if isinstance(had, list) and len(had) == 2 and isinstance(had[1], (int, float)) and not isinstance(had[1], bool) else None
            if t is None or newest[p][0] > t:  # only a later row replaces a stamp; never a time newer than the evidence
                shas[p] = [newest[p][1], newest[p][0]]
                d["sha"] = shas
        if isinstance(got, dict) and isinstance(got.get("cursor"), str):
            st["cursor"] = got["cursor"]
        _fmf_save(cache_path, d)
        write_private(_fm_state_path(d), json.dumps(st))
        if not (isinstance(got, dict) and got.get("more")):
            return None


def filemap_prune_own(cache_path, d, call, workbook_id):
    """Daily: delete this box's own rows whose path is gone here and not in HEAD (an empty tree list prunes nothing), and with
    DATASTASH_FILEMAP_SYNC_ROWS = N > 0 the own rows past the top N by score. 1,000 keys a call. Never another box's key."""
    st = _fm_state_load(d)
    now = time.time()
    at = st.get("pruned_own_at")
    if isinstance(at, (int, float)) and now - at < 86400:
        return None
    root = _fm_newest_root(d)
    if root is None:
        return None
    tracked = set(x for x in _git(root, "ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0") if x)
    if not tracked:
        return None
    box, paths = filemap_box_id(), d["paths"]
    own = {rid: v[0] for rid, v in st["rows"].items() if isinstance(v, list) and len(v) in (4, 5) and v[1] == box}
    drop = set()
    for rid, p in own.items():
        e = paths.get(p)
        if (not isinstance(e, list) or e[3]) and p not in tracked:
            drop.add(rid)
    try:
        n = int(os.environ.get("DATASTASH_FILEMAP_SYNC_ROWS") or FILEMAP_SYNC_ROWS or 0)
    except ValueError:
        n = 0
    if n > 0:  # the same score as the push: log2(1 + count) - age in days
        rank = sorted(paths, key=lambda k: -(math.log2(1 + paths[k][0] + paths[k][1]) - (now - (paths[k][2] or now)) / 86400))
        top = set(rank[:n])
        drop |= {rid for rid, p in own.items() if p not in top}
    keys = sorted({f"{d['repo']}|{own[rid]}|{box}" for rid in drop})
    for i in range(0, len(keys), 1000):
        api_json("POST", ROWS_PATH + "/delete", call, timeout=FM_PULL_TIMEOUT,
                 body={"workbook_id": workbook_id, "tab": FM_TAB, "keys": keys[i:i + 1000]})
    st["pruned_own_at"] = now
    write_private(_fm_state_path(d), json.dumps(st))
    return None


def filemap_blob(data, form="sha1"):
    """The git blob hash of data: sha1 (or sha256) of b"blob <n>\\0" + data."""
    h = hashlib.sha256 if form == "sha256" else hashlib.sha1
    return h(b"blob %d\0" % len(data) + data).hexdigest()


def filemap_fresh(stored, path):
    """True only when stored is 40 or 64 lowercase hex and the file (readable, at most 4 MB) hashes to it. Anything else is False."""
    try:
        if not isinstance(stored, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", stored):
            return False
        with open(path, "rb") as f:
            data = f.read(FM_BLOB_MAX + 1)
        if len(data) > FM_BLOB_MAX:
            return False
        return filemap_blob(data, "sha1" if len(stored) == 40 else "sha256") == stored
    except Exception:  # noqa: BLE001
        return False
