# XLI-932h: the file map's host. A hook only records (comp_a_25) and kicks: filemap_kick makes at most one detached worker per
# unit per minute and returns at once (no cache read, no lock, no network, no wait). The worker, the command "filemap-work",
# does all the cache work: per unit, under a per-cache lock it never waits on, it calls b2's filemap_fold and (daily)
# filemap_prune, inside a hard time budget. Every failure is counted in STATE/filemap-stats.json, never printed.
# Paths only, local, never sent. Other parts' names are used only inside functions (run time), never at load time.
FILEMAP_RATE_S = 60
FILEMAP_BUDGET_S = 30


def _filemap_stat(name, stage=None):
    """Bump a counter in STATE/filemap-stats.json {"spawned", "busy", "killed", "failed": {stage: n}, "hook_fail"}. Never raises."""
    try:
        path = os.path.join(STATE, "filemap-stats.json")
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        d = d if isinstance(d, dict) else {}
        for k in ("spawned", "busy", "killed", "hook_fail"):
            if not isinstance(d.get(k), int):
                d[k] = 0
        if not isinstance(d.get("failed"), dict):
            d["failed"] = {}
        if stage is not None:
            d["failed"][stage] = (d["failed"].get(stage) if isinstance(d["failed"].get(stage), int) else 0) + 1
        elif name != "failed":
            d[name] = d.get(name, 0) + 1
        write_private(path, json.dumps(d, separators=(",", ":")))
    except Exception:  # noqa: BLE001
        pass


def filemap_kick(units):
    """Start the worker for the units whose stamp STATE/filemap-due-<U> is missing or over 60 s old: touch their stamps, then ONE
    detached `filemap-work` for them all. None due -> nothing. A spawn error propagates (the hook's recorder counts it)."""
    now, due = time.time(), []
    for u in units:
        if not (isinstance(u, str) and FM_UNIT_RE.fullmatch(u)) or u in due:
            continue
        try:
            age = now - os.stat(os.path.join(STATE, "filemap-due-" + u)).st_mtime
        except OSError:
            age = None
        if age is None or age > FILEMAP_RATE_S:
            due.append(u)
    if not due:
        return
    for u in due:
        p = os.path.join(STATE, "filemap-due-" + u)
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600))
        os.utime(p, (now, now))
    spawn_detached([sys.executable, os.path.realpath(__file__), "filemap-work", *due], STATE)
    _filemap_stat("spawned")


class _FileMapLock:
    """One worker per cache at a time (a second one skips; it does not wait)."""

    def __init__(self, cache):
        self.path = cache + ".lock"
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


def _fmw_first(U):
    """The first usable journal line of unit U (its journal, else a leftover .folding file); None when none or no file."""
    base = f"filemap-journal-{U}"
    names = [base + ".jsonl"] + sorted(n for n in os.listdir(STATE) if n.startswith(base + ".folding-"))
    for n in names:
        try:
            with open(os.path.join(STATE, n), errors="replace") as f:
                for _ in range(50):
                    line = f.readline()
                    if not line:
                        break
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and isinstance(rec.get("p"), str) and os.path.isabs(rec["p"]):
                        return rec
        except OSError:
            continue
    return None


def _fmw_cache(rec):
    """The cache path a journal's first line belongs to: its repo's cache, else the private cache of its start folder."""
    p = rec["p"]
    sr = _start_rec(rec.get("s"))
    folder = sr["folder"] if sr else None
    root = _fm_root(p, {})
    if root is not None:
        memo_path = os.path.join(STATE, "filemap-roots.json")
        ids = read_json(memo_path, {})
        ctx = {"ids": ids if isinstance(ids, dict) else {}, "dirty": False}
        rid = _fmf_repo_id(root, ctx)
        if ctx["dirty"]:
            try:
                write_private(memo_path, json.dumps(ctx["ids"], separators=(",", ":")))
            except OSError:
                pass
        if not rid.startswith("local/"):
            return _fmf_repo_path(rid)
    return os.path.join(STATE, "filemap-private-" + _fmf_slug(folder or root or os.path.dirname(p)) + ".json")


def cmd_filemap_work(args):
    """The detached worker: for each unit, fold its journal (and prune a cache last pruned over 24 h ago) under the cache's lock.
    A held lock skips the unit (busy +1, journal kept). Past the budget the process is stopped with 124. Prints nothing; exit 0."""
    try:
        budget = float(os.environ.get("DATASTASH_FILEMAP_BUDGET_S") or FILEMAP_BUDGET_S)
    except ValueError:
        budget = FILEMAP_BUDGET_S

    def over():
        _filemap_stat("killed")
        os._exit(124)
    timer = threading.Timer(budget, over)
    timer.daemon = True
    timer.start()
    try:
        for U in args:
            if not (isinstance(U, str) and FM_UNIT_RE.fullmatch(U)):
                continue
            try:
                rec = _fmw_first(U)
                if rec is None:
                    continue
                cache = _fmw_cache(rec)
            except Exception:  # noqa: BLE001
                _filemap_stat("failed", "resolve")
                continue
            try:
                with _FileMapLock(cache) as got:
                    if not got:
                        _filemap_stat("busy")
                        continue
                    try:
                        filemap_fold(U, cache)
                    except Exception:  # noqa: BLE001
                        _filemap_stat("failed", "fold")
                    try:
                        at = _fmf_load(cache)["pruned_at"]
                        if not isinstance(at, (int, float)) or time.time() - at > FM_DAY_S:
                            filemap_prune(cache)
                    except Exception:  # noqa: BLE001
                        _filemap_stat("failed", "prune")
                    try:  # sync a repo cache at most every 600 s; a closed gate counts as a round
                        d = _fmf_load(cache)
                        s = d["synced_at"]
                        if isinstance(d["repo"], str) and not d["repo"].startswith("local/") and (
                                not isinstance(s, (int, float)) or time.time() - s > 600):
                            g = filemap_sync_gate(d)
                            try:  # XLI-936 d0: the blob hashes the push below sends; no credential needed, so whatever g says
                                filemap_stamp(cache, d)
                            except Exception:  # noqa: BLE001
                                _filemap_stat("failed", "stamp")
                            for stage, fn in (("push", filemap_push), ("pull", filemap_pull), ("prune_own", filemap_prune_own)):
                                try:
                                    if g:
                                        fn(cache, d, *g)
                                except Exception:  # noqa: BLE001
                                    _filemap_stat("failed", stage)
                            d["synced_at"] = time.time()
                            _fmf_save(cache, d)
                    except Exception:  # noqa: BLE001
                        _filemap_stat("failed", "sync")
            except Exception:  # noqa: BLE001
                _filemap_stat("failed", "lock")
    finally:
        timer.cancel()
    return 0
