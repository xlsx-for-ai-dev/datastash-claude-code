def _map_save_local(root, m):
    ensure_dirs()
    write_private(map_local_path(root), json.dumps(m, separators=(",", ":")))


class _MapLock:
    """One map refresh per repo at a time on this computer (a second one skips; it does not wait)."""

    def __init__(self, root):
        self.path = map_local_path(root) + ".lock"
        self.fd = None

    def __enter__(self):
        ensure_dirs()
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        if fcntl is None:
            return True
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def __exit__(self, *a):
        if fcntl is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(self.fd)


def map_root(folder):
    top = _git(folder, "rev-parse", "--show-toplevel") if folder and os.path.isdir(folder) else ""
    return os.path.realpath(top) if top else None


def map_read_tab(agent, key, tab):
    """The map tab's rows by key ({} when there is no such tab, or this agent does not reach it)."""
    out, cursor = {}, None
    for _ in range(10000):
        q = {"workbook_id": agent["workbook_id"], "tab": tab, "limit": MAP_PAGE}
        if cursor:
            q["after"] = cursor
        try:
            body = api_json("GET", ROWS_PATH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote), key, timeout=60)
        except ApiError as e:
            if e.status == 404:
                return out
            raise
        for r in body.get("rows") or []:
            c = r.get("cells") if isinstance(r, dict) and not r.get("deleted") else None
            if isinstance(c, dict) and isinstance(c.get("key"), str):
                out[c["key"]] = c
        cursor = body.get("cursor")
        if not body.get("more") or not cursor:
            return out
    return out


def _map_tool(key, name, args):
    is_err, body = mcp_tool(key, name, args, timeout=120)
    if is_err:
        raise ApiError(400, body)
    return body


def map_upload(agent, key, tab, entries, old, sha):
    """Write the map into the tab: only rows that changed, the rows gone removed, then the head row (the sha) last."""
    wb = agent["workbook_id"]
    new = {}
    for e in entries:
        r = map_row(e)
        new[r["key"]] = r
    send = [r for k, r in new.items() if not _map_same(old.get(k), r)]
    gone = [k for k in old if k not in new and k != MAP_META_KEY]
    for i in range(0, len(send), MAP_UPSERT_CHUNK):
        _map_tool(key, "ledger_rows_upsert", {"workbook_id": wb, "tab": tab, "rows": send[i:i + MAP_UPSERT_CHUNK], "key": "key"})
    for i in range(0, len(gone), MAP_DELETE_CHUNK):
        _map_tool(key, "ledger_rows_delete", {"workbook_id": wb, "tab": tab, "keys": gone[i:i + MAP_DELETE_CHUNK]})
    head = {"key": MAP_META_KEY, "path": "", "line": 0, "kind": "meta", "name": "head", "sha": sha,
            "purpose": f"The project map of commit {sha[:12]}: {len(new)} entries, built {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}."}
    _map_tool(key, "ledger_rows_upsert", {"workbook_id": wb, "tab": tab, "rows": [head], "key": "key"})
    return len(send), len(gone)
