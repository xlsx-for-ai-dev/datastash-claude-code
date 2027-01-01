import contextlib
import struct


def cmd_listen(_args, printer=None, forced=None):
    """Background hook (async + asyncRewake). Long-polls the inbox; exit 2 wakes the session when new items arrive; a one-shot headless run's last Stop ends it (XLI-1488).
    With printer (the watch command), prints a line per wake instead and keeps going.
    Pacing: a burst of arrivals is gathered into one wake, and wakes are at least WAKE_MIN_SECONDS apart (the time of
    the last wake is kept in the state, so a listener restarted by the Stop hook keeps the same pace).
    XLI-374 (11-24): a hook listener that hits a fault it does not know starts over after a backoff (while its session
    runs) instead of ending with nobody to restart it."""
    inp = hook_input() if printer is None else {}
    if printer is None and forced is None and one_shot_stop(inp):
        stop_session_listeners(str(inp.get("session_id") or ""), _session_pid())
        return 0
    if printer is None:
        hook_heartbeat("listen", inp)
    if printer is not None or forced is not None:
        r = _listen_start(inp, printer, forced)
        return 0 if r == LISTEN_RESTART else r
    parent = _session_pid()
    wait = CRASH_BACKOFF_START
    while True:
        try:
            r = _listen_start(inp, printer, forced)
            if r == LISTEN_RESTART:
                continue  # XLI-516: the same session, on this folder's fresh agent
            if r != LISTEN_SWITCH:
                return r
            listener_switch(str(inp.get("session_id") or ""), sys.argv[1:])  # XLI-506: returns only when it failed
            continue
        except Exception as e:  # noqa: BLE001
            log("listen", f"listen: unexpected {type(e).__name__} at start; starts over in {wait}s")
        if _session_holds_lock(str(inp.get("session_id") or ""), parent):
            log("listen", "listen: this session already listens; the retry exits")
            return 0  # XLI-704: never a second, lock-less listener of the same session
        _sleep(wait * random.uniform(0.8, 1.2), parent)
        if parent is not None and not _parent_alive(parent):
            return 0
        wait = min(wait * 2, CRASH_BACKOFF_MAX)


# --- XLI-1488 part 3a: the per-session hook server. A tool-call hook (scripts/hookc) asks this long-lived process over a
# socket instead of starting the whole plugin. It is NOT the listener (which exits on every wake and never runs in a
# folder with no agent): it copies the MausBot bridge's lifetime (comp_m): detached start, one flock for its whole
# life, a stop check each tick (plugin copy gone or changed, box removed, its session's Claude Code process gone).
HOOK_SERVER_CMD = "hook-server"
HOOK_TICK = 0.5            # seconds between stop checks (the parent-death exit lands within about 1 s)
HOOK_IDLE_NO_PARENT = 600  # a server no hook ever named a Claude Code process to ends after this long
HOOK_PATH_MAX = 100        # an AF_UNIX path is limited to 107 bytes: a longer one means no server (hooks start in full)
HOOK_REQUEST_MAX = 32 << 20
HOOK_ENV_PREFIXES = ("CLAUDE_", "DATASTASH_")
_HOOK_LOCK = threading.Lock()  # one call at a time (calls take tens of ms; parallel tool calls queue)
_HOOK_PPID = {"real": os.getppid}


def hook_paths(sid):
    """(socket, lock, calls folder) of one session's hook server, all in the plugin's private state folder."""
    d = os.path.join(STATE, "hook")
    return os.path.join(d, f"{sid}.sock"), os.path.join(d, f"{sid}.lock"), os.path.join(d, "calls")


def hook_server_kick(inp):
    """Start this session's hook server (detached) unless its lock is held. Never raises; True when started. Called by
    SessionStart and by every fallback full start, so a dead server is back by the next tool call."""
    try:
        sid = inp.get("session_id") if isinstance(inp, dict) else None
        if not (isinstance(sid, str) and re.fullmatch(SID_RE, sid)) or fcntl is None or not hasattr(socket, "AF_UNIX"):
            return False
        sock, lock, _calls = hook_paths(sid)
        if len(os.fsencode(sock)) > HOOK_PATH_MAX or _lock_held(lock):
            return False
        pid = _session_pid()
        start = _proc_start(pid)
        env = {k: v for k, v in os.environ.items() if k not in ("DATASTASH_HOOK_CALL_ID", "DATASTASH_HOOK_RECORDERS")}
        cwd = os.getcwd()
        argv = [sys.executable, os.path.realpath(__file__), HOOK_SERVER_CMD, sid]
        if start is not None and pid > 1:
            argv += [str(pid), str(start)]
        spawn_detached(argv, cwd, env=env)
        return True
    except Exception:  # noqa: BLE001  never in a hook's way
        return False


def _hook_take_lock(sid):
    """The one hook server per session: an flock held for its whole life. Its record: pid, start, release."""
    ensure_dirs()
    d = os.path.dirname(hook_paths(sid)[1])
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    fd = os.open(hook_paths(sid)[1], os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, json.dumps({"pid": os.getpid(), "start": _proc_start(os.getpid()), "release": PLUGIN_VERSION}).encode())
    return fd


def _hook_parent_gone(parent):
    """True when the Claude Code process the hooks named is gone (a reused pid has another start time)."""
    return parent is not None and _proc_start(parent[0]) != parent[1]


def _hook_stop_why(state):
    """Why the hook server ends now, or None (as _bridge_stop_why: stale copy, removed box; plus its session's process)."""
    stale = _bridge_stale()
    if stale:
        return stale
    if box_gone():
        return "datastash was removed from this computer"
    if _hook_parent_gone(state["parent"]):
        return "its Claude Code process is gone"
    if state["parent"] is None and time.time() - state["born"] > HOOK_IDLE_NO_PARENT:
        return "no hook named its Claude Code process"
    return None


def _hook_peer_ok(conn):
    """Only this user's own processes (SO_PEERCRED where there is one; the folder and socket are mode 700/600 anyway)."""
    cred = getattr(socket, "SO_PEERCRED", None)
    if cred is None:
        return True
    try:
        _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, cred, struct.calcsize("3i")))
        return uid == os.getuid()
    except (OSError, struct.error):
        return False


def _hook_read(conn):
    chunks, size = [], 0
    while True:
        d = conn.recv(1 << 20)
        if not d:
            return b"".join(chunks)
        size += len(d)
        if size > HOOK_REQUEST_MAX:
            return None
        chunks.append(d)


def _hook_claim(calls, call):
    """The call-id claim (an O_EXCL create of calls/<id>); False when the other side holds it."""
    os.makedirs(calls, mode=0o700, exist_ok=True)
    try:
        os.close(os.open(os.path.join(calls, call), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except FileExistsError:
        return False


def _hook_ppid():
    call = _HOOK_CALL.get()
    return call["ppid"] if call is not None and call.get("ppid") else _HOOK_PPID["real"]()


def hook_run_call(req):
    """cmd_agent_tool for one request, as the hook would run it: its stdin is req["stdin"], its stdout and stderr
    are kept. The gates run exactly as in a full start. Returns {"code", "out", "err"}."""
    raw = base64.b64decode(req["stdin"]).decode("utf-8", "replace")
    env = {k: v for k, v in (req.get("env") or {}).items()
           if isinstance(k, str) and isinstance(v, str) and k.startswith(HOOK_ENV_PREFIXES)}
    out, err, code = io.StringIO(), io.StringIO(), 0
    with _HOOK_LOCK:
        saved = {k: v for k, v in os.environ.items() if k.startswith(HOOK_ENV_PREFIXES)}
        for k in saved:
            os.environ.pop(k, None)
        os.environ.update(env)
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = "/"
        if isinstance(req.get("cwd"), str) and os.path.isdir(req["cwd"]):
            os.chdir(req["cwd"])
        tok = _HOOK_CALL.set({"raw": raw, "ppid": req.get("ppid")})
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    rc = cmd_agent_tool([])
                    code = rc if isinstance(rc, int) else 0
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        finally:
            _HOOK_CALL.reset(tok)
            os.chdir(cwd)
            for k in [k for k in os.environ if k.startswith(HOOK_ENV_PREFIXES)]:
                os.environ.pop(k, None)
            os.environ.update(saved)
    return mem_inject({"code": code, "out": out.getvalue(), "err": err.getvalue()}, raw)


def _hook_serve(conn, state, calls):
    """One request: read it fully, claim its id, run it, answer (and keep calls/<id>.out for a fallback that waits)."""
    try:
        conn.settimeout(10)
        if not _hook_peer_ok(conn):
            return
        data = _hook_read(conn)
        req = json.loads(data) if data else None
        if not isinstance(req, dict) or not re.fullmatch(r"[0-9a-f-]{32,36}", str(req.get("call"))):
            return
        args = req.get("args")
        is_mem = isinstance(args, list) and args[:1] == ["mem"] and all(isinstance(a, str) for a in args)
        if req.get("v") != PLUGIN_VERSION or not (args in (["agent-tool"], ["answer-check"]) or is_mem):
            conn.sendall(json.dumps({"mismatch": True}).encode())  # another release: the hook starts in full
            return
        if is_mem:  # XLI-1488 M: a lookup in memory (no claim, no call lock: it never waits behind a tool call's hook)
            conn.sendall(json.dumps(mem_answer(args[1:], req.get("cwd"))).encode())
            return
        if args == ["answer-check"]:  # XLI-1491: the Stop hook's check, from memory (no claim: it runs nothing)
            conn.sendall(json.dumps(answer_check_answer(_MEM["m"])).encode())
            return
        pid, start = req.get("ppid"), req.get("pstart")
        if isinstance(pid, int) and pid > 1 and isinstance(start, str):
            state["parent"] = (pid, start)  # the process hookc named as its session's Claude Code
        if not _hook_claim(calls, req["call"]):
            return  # the hook gave up and ran the call itself
        try:
            answer = hook_run_call(req)
        except Exception:  # noqa: BLE001  the call is claimed: the hook runs it in full, recorders off
            conn.sendall(json.dumps({"fail": True}).encode())
            return
        body = json.dumps(answer).encode()
        try:
            conn.sendall(body)
        except OSError:
            pass
        tmp = os.path.join(calls, f".{req['call']}.tmp")
        with open(tmp, "wb") as f:
            f.write(body)
        os.replace(tmp, os.path.join(calls, req["call"] + ".out"))
    except Exception:  # noqa: BLE001  one bad request never ends the server
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


def _hook_sweep(calls):
    """Remove claims and answers older than 10 minutes."""
    try:
        now = time.time()
        for n in os.listdir(calls):
            p = os.path.join(calls, n)
            if now - os.lstat(p).st_mtime > 600:
                os.unlink(p)
    except OSError:
        pass


def cmd_hook_server(args):
    """`datastash hook-server SESSION_ID [PID START]` (started by the session start and by a fallback, never by hand):
    answers this session's tool-call hooks over a socket in the private state folder, until its session is gone."""
    if args and args[0] == "--mem":
        return cmd_mem_live(args[1:])
    sid = args[0] if args and isinstance(args[0], str) and re.fullmatch(SID_RE, args[0]) else None
    if sid is None or fcntl is None or not hasattr(socket, "AF_UNIX"):
        return 0
    path, _lock, calls = hook_paths(sid)
    if len(os.fsencode(path)) > HOOK_PATH_MAX:
        return 0
    own = _hook_take_lock(sid)
    if own is None:
        return 0  # this session's hook server runs already
    state = {"parent": None, "born": time.time()}
    if len(args) >= 3 and args[1].isdigit() and int(args[1]) > 1:
        state["parent"] = (int(args[1]), args[2])
    srv = None
    try:
        try:
            os.unlink(path)
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        os.chmod(path, 0o600)
        srv.listen(64)
        signal.signal(signal.SIGCHLD, signal.SIG_IGN)  # a background post is never left a zombie
        signal.signal(signal.SIGTERM, lambda *_a: os._exit(0))
        os.getppid = _hook_ppid  # a call sees its hook's parent as its own (the session process walk)
        log(sid, "hook server: start")
        _mem_boot()  # XLI-1488 M: the memory and its feeds (own thread each)

        def accept():
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=_hook_serve, args=(conn, state, calls), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        tick = 0
        while True:
            why = _hook_stop_why(state)
            if why:
                log(sid, f"hook server: {why}; stops")
                return 0
            tick += 1
            if tick % 120 == 0:
                _hook_sweep(calls)
            time.sleep(HOOK_TICK)
    finally:
        try:
            if srv is not None:
                srv.close()
            os.unlink(path)
        except OSError:
            pass
        os.close(own)


# --- XLI-1488 parts M and T: the hook server's memory. It keeps the agent's hot dds data (own status, unhandled inbox
# headers, Process Tracking rows, the build list, Job facts rows) current from the change feed (one long wait per source,
# the same REST doors the listener uses; no new API) and answers `hookc mem ...` from it with {ms, calls, age_s}. A source
# whose wait has not answered in MEM_FRESH seconds (or whose last wait failed) is not current: that lookup reads live.
# Gates never read it (`datastash step`, card-facts stay live; `mem card` is live unless --from-memory). T: a message
# that arrives while the agent works is recorded as seen here (no server mark) and shown once, as a header, in the
# next PreToolUse or PostToolUse answer's additionalContext (the plugin's own context only; never the body).
MEM_TABS = (("steps", "Process Tracking"), ("build", "Build list"), ("facts", "Job facts"))
MEM_WAIT = 25            # seconds one feed wait holds (the doors' own cap)
MEM_FRESH = 60           # a copy older than this is never served as current
MEM_STATUS_EVERY = 30    # the status read's error pace (a failed read waits this long); the status wait is the feed
MEM_PAGES_MAX = 60
MEM_START_CAP = 1500     # the "dds now" block's default cap (the agent's own start_cap wins; 0 means no block)
MEM_ROWS_SHOWN = 200
MEM_HEADERS_MAX = 5      # headers one hook answer carries
MEM_CONTEXT_MAX = 1500
MEM_REPEAT_SECONDS = 15  # XLI-1491: an open message is shown again after this long, in every tool round, until answered
_MEM = {"m": None}


class _MemMiss(Exception):
    pass


def _mem_get(m, path, q, timeout):
    return api_json("GET", path + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote), m.key, timeout=timeout)


def _mem_cells(r):
    c = r.get("cells") if isinstance(r, dict) else None
    if not isinstance(c, dict):
        c = r.get("values") if isinstance(r, dict) else None
    return c if isinstance(c, dict) else {}


def _mem_rid(r):
    for k in ("row_id", "id", "key"):
        if r.get(k) is not None:
            return str(r[k])
    return json.dumps(_mem_cells(r), sort_keys=True)


def _mem_header(it):
    return {"id": it.get("message_id", it.get("id")), "from": it.get("from_name") or it.get("from") or it.get("sender"),
            "kind": it.get("kind"), "status": it.get("status"), "open": _mem_is_open(it)}


def _mem_is_open(it):
    """XLI-1491: a counted message (the server gave it an answer clock) that no reply has closed and the server has not ended."""
    return bool(it.get("answer_due_at")) and not it.get("answered_at") and not it.get("closed_reason")


def _mem_card_rows(rows, card):
    pat = re.compile(r"(?<![\w-])" + re.escape(card) + r"(?!\d)", re.I)
    return [c for c in rows if any(isinstance(v, str) and pat.search(v) for v in c.values())]


class _Mem:
    def __init__(self, agent, key):
        self.agent, self.key, self.wb = agent, key, agent["workbook_id"]
        self.lock = threading.Lock()
        self.kick = threading.Event()
        self.inbox, self.inbox_cur, self.inbox_at, self.inbox_ok = {}, None, None, False
        self.status, self.status_at, self.status_ok = None, None, False
        self.status_seq = None  # XLI-1488: the status answer's seq; the status wait's cursor
        self.tabs = {k: {"rows": {}, "cur": None, "at": None, "ok": False, "partial": False} for k, _t in MEM_TABS}
        self.pending = []
        self.live = False  # `hookc mem` with no host: nothing is kept, every lookup reads once

    # ---- the readers (each a thread; a failed read marks its source not current and tries again)
    def page_all(self, path, q, items_key, first_wait=0):
        """Every page after q's cursor, no wait: (items, last cursor, pages, partial)."""
        items, cur, pages = [], q.get("after"), 0
        while pages < MEM_PAGES_MAX:
            qq = dict(q, limit=200)
            if cur is not None:
                qq["after"] = cur
            out = _mem_get(self, path, qq, 20)
            pages += 1
            if not isinstance(out, dict) or not isinstance(out.get(items_key), list):
                raise _MemMiss("unreadable page")
            items.extend(x for x in out[items_key] if isinstance(x, dict))
            if out.get("cursor") is not None:
                cur = str(out["cursor"])
            if not out.get("more"):
                return items, cur, pages, False
        return items, cur, pages, True

    def inbox_loop(self):
        back = 1.0
        while True:
            try:
                first = self.inbox_cur is None
                if first:
                    items, cur, _n, _p = self.page_all(INBOX_PATH, {"workbook_id": self.wb}, "messages")
                else:
                    out = _mem_get(self, INBOX_PATH, {"workbook_id": self.wb, "after": self.inbox_cur, "limit": 200,
                                                     "wait": MEM_WAIT}, MEM_WAIT + 15)
                    items = [x for x in (out.get("messages") or []) if isinstance(x, dict)] if isinstance(out, dict) else None
                    if items is None or not isinstance(out.get("cursor"), (str, int)):
                        raise _MemMiss("unreadable page")
                    cur = str(out["cursor"])
                fresh = []
                with self.lock:
                    for it in items:
                        h = _mem_header(it)
                        if h["id"] is None:
                            continue
                        if h["status"] == "handled" and not h["open"]:  # XLI-1491: a handled message still open stays
                            self.inbox.pop(h["id"], None)
                            continue
                        if not first and h["status"] == "new" and h["id"] not in self.inbox:
                            fresh.append(h)
                        if h["id"] in self.inbox:
                            for k in ("seen_at", "shown_at"):
                                if k in self.inbox[h["id"]]:
                                    h[k] = self.inbox[h["id"]][k]
                        self.inbox[h["id"]] = h
                    self.inbox_cur, self.inbox_at, self.inbox_ok = cur, time.time(), True
                for h in fresh:  # T: recorded seen here, then shown at the next tool hook
                    self.note_arrival(h)
                if items and not first:
                    self.kick.set()
                back = 1.0
            except Exception:  # noqa: BLE001
                self.inbox_ok = False
                time.sleep(back)
                back = min(back * 2, 10.0)

    def note_arrival(self, h):
        """T: seen is this host's own record (no mark on the server: its status stays "new", so the Stop hook's listener
        still wakes for the message); `mem inbox` lists it with seen_at. Then the header waits for the next tool hook."""
        with self.lock:
            h["seen_at"] = round(time.time(), 3)
            self.pending.append(h)

    def tab_loop(self, kind, name):
        t = self.tabs[kind]
        back = 1.0
        while True:
            try:
                first = t["cur"] is None
                if first:
                    items, cur, _n, partial = self.page_all(ROWS_PATH, {"workbook_id": self.wb, "tab": name}, "rows")
                else:
                    out = _mem_get(self, ROWS_PATH, {"workbook_id": self.wb, "tab": name, "after": t["cur"], "limit": 200,
                                                    "wait": MEM_WAIT}, MEM_WAIT + 15)
                    items = [x for x in (out.get("rows") or []) if isinstance(x, dict)] if isinstance(out, dict) else None
                    if items is None:
                        raise _MemMiss("unreadable page")
                    cur, partial = str(out.get("cursor", t["cur"])), False
                with self.lock:
                    if first:
                        t["rows"] = {}
                    for r in items:
                        if r.get("deleted"):
                            t["rows"].pop(_mem_rid(r), None)
                        else:
                            t["rows"][_mem_rid(r)] = _mem_cells(r)
                    t["cur"], t["at"], t["ok"] = cur, time.time(), True
                    t["partial"] = t["partial"] or partial if not first else partial
                if items and not first:
                    self.kick.set()
                back = 1.0
            except ApiError as e:
                if e.status in (403, 404):  # no such tab for this agent: empty, looked at again in a minute
                    with self.lock:
                        t["rows"], t["cur"], t["at"], t["ok"] = {}, None, time.time(), True
                    time.sleep(MEM_FRESH / 2)
                    continue
                t["ok"] = False
                if e.status in (400, 410):
                    t["cur"] = None  # a cursor the server dropped: start again from a snapshot
                time.sleep(back)
                back = min(back * 2, 10.0)
            except Exception:  # noqa: BLE001
                t["ok"] = False
                time.sleep(back)
                back = min(back * 2, 10.0)

    def status_loop(self):
        while True:
            try:
                self.status_now(wait=self.status_seq is not None)  # XLI-1488: the status wait is the feed
            except Exception:  # noqa: BLE001
                self.status_ok, self.status_seq = False, None
                time.sleep(MEM_STATUS_EVERY)
                continue
            time.sleep(0.5)  # a burst of changes is one read

    def status_kick_loop(self):
        while True:  # an inbox or tab item kicks one plain status read (an answer to an ask moves no status seq)
            self.kick.wait()
            self.kick.clear()
            time.sleep(0.5)
            try:
                self.status_now()
            except Exception:  # noqa: BLE001
                self.status_ok = False

    def status_now(self, wait=False):
        q = {"workbook_id": self.wb}
        if wait:
            q.update({"after": self.status_seq, "wait": MEM_WAIT})
        body = _mem_get(self, STATUS_PATH, q, MEM_WAIT + 15 if wait else 15)
        if not isinstance(body, dict):
            raise _MemMiss("unreadable status")
        with self.lock:
            self.status, self.status_at, self.status_ok = _mem_own_status(body, self.agent), time.time(), True
            self.status_seq = body["seq"] if isinstance(body.get("seq"), int) else None
        return self.status

    # ---- what a lookup reads: (data, age_s, calls); a source not current is read live, once
    def fresh(self, at, ok):
        return not self.live and ok and at is not None and time.time() - at < MEM_FRESH

    def healthy(self):
        """Every feed answered inside MEM_FRESH and none has failed since."""
        return self.fresh(self.inbox_at, self.inbox_ok) and all(self.fresh(t["at"], t["ok"]) for t in self.tabs.values())

    def get_status(self):
        if self.fresh(self.status_at, self.status_ok) and self.healthy():
            return self.status, round(time.time() - self.status_at, 1), 0
        return self.status_now(), 0.0, 1

    def get_inbox(self):
        if self.fresh(self.inbox_at, self.inbox_ok):
            with self.lock:
                return sorted(self.inbox.values(), key=lambda h: str(h["id"]).zfill(20)), round(time.time() - self.inbox_at, 1), 0
        items, _cur, pages, _p = self.page_all(INBOX_PATH, {"workbook_id": self.wb}, "messages")
        hs = [h for h in map(_mem_header, items) if h["id"] is not None and (h["status"] != "handled" or h["open"])]
        return hs, 0.0, pages

    def get_tab(self, kind):
        t = self.tabs[kind]
        if self.fresh(t["at"], t["ok"]):
            with self.lock:
                return list(t["rows"].values()), round(time.time() - t["at"], 1), 0
        items, _cur, pages, _p = self.page_all(ROWS_PATH, {"workbook_id": self.wb, "tab": dict(MEM_TABS)[kind]}, "rows")
        return [_mem_cells(r) for r in items if not r.get("deleted")], 0.0, pages

    def open_headers(self):
        """XLI-1491: the open (counted, unanswered) messages in this host's copy."""
        with self.lock:
            return [h for h in self.inbox.values() if h.get("open")]

    def due_open(self, now):
        """The open message not shown for the longest time and not in the last MEM_REPEAT_SECONDS (every open message not shown in the last 15 s), marked shown now. Messages that just arrived are shown by take_pending."""
        with self.lock:
            due = sorted((h for h in self.inbox.values() if h.get("open") and now - h.get("shown_at", 0) >= MEM_REPEAT_SECONDS),
                         key=lambda h: (h.get("shown_at", 0), str(h["id"]).zfill(20)))
            for h in due:
                h["shown_at"] = now
        return due

    def take_pending(self):
        """The headers to show now (at most MEM_HEADERS_MAX; the rest stay for the next call) as one line each."""
        with self.lock:
            if not self.pending:
                return []
            out, self.pending = self.pending[:MEM_HEADERS_MAX], self.pending[MEM_HEADERS_MAX:]
        return out


def _mem_own_status(body, agent):
    """The caller's own status entry out of the status answer when it lists agents, else the answer (long lists cut)."""
    aid = str(agent.get("agent_id") or "").lower()
    for k in ("statuses", "agents", "rows"):
        if isinstance(body.get(k), list):
            rows = [r for r in body[k] if isinstance(r, dict)]
            mine = [r for r in rows if aid and str(r.get("agent_id") or "").lower() == aid]
            return {k: (mine or rows)[:20]}
    return body


def _mem_make():
    """The memory object for this process's agent (its folder's own agent only, on its own key), or None."""
    idn = identity(lookup=True)  # key mode only: a folder-mode (computer sign-in) call has no key of its own to wait on
    agent, key = (idn.agent, idn.call) if idn is not None and idn.mode == "key" else (None, None)
    if agent is None or agent.get("via") or not agent.get("workbook_id") or not isinstance(key, str) or not key:
        return None
    return _Mem(agent, key)


def _mem_boot():
    """Start the memory for this host's agent and its feeds. Never raises."""
    try:
        m = _mem_make()
        if m is None:
            return
        _MEM["m"] = m
        threads = [m.inbox_loop, m.status_loop, m.status_kick_loop] + [(lambda k=k, n=n: m.tab_loop(k, n)) for k, n in MEM_TABS]
        for fn in threads:
            threading.Thread(target=fn, daemon=True).start()
    except Exception:  # noqa: BLE001
        _MEM["m"] = None


def cmd_mem_live(args):
    """`datastash hook-server --mem WHAT ...` (what `hookc mem` runs when no hook server answers): the same lookup with
    no memory, ONE live read from the dds door, printed as the same one JSON line (calls is what it read), exit 0."""
    try:
        m = _mem_make()
    except Exception:  # noqa: BLE001
        m = None
    if m is not None:
        m.live = True
        _MEM["m"] = m
    ans = mem_answer(args, os.getcwd())
    sys.stdout.write(ans["out"])
    sys.stdout.flush()
    return 0 if m is not None else 1


def _mem_json(what, t0, calls, age, data, **kw):
    return json.dumps(dict(kw, what=what, ms=round((time.perf_counter() - t0) * 1000, 3), calls=calls, age_s=age, data=data),
                      separators=(",", ":"), default=str) + "\n"


def _mem_start_cap(cwd):
    try:
        v = (identity_agent() or _MEM["m"].agent).get("start_cap")
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else MEM_START_CAP
    except Exception:  # noqa: BLE001
        return MEM_START_CAP


def _mem_status_text(st):
    if isinstance(st, dict):
        for k in ("status", "text", "line", "state"):
            if isinstance(st.get(k), str):
                return st[k]
        for v in st.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                for k in ("status", "text", "line", "state"):
                    if isinstance(v[0].get(k), str):
                        return v[0][k]
    return json.dumps(st, separators=(",", ":"), default=str)[:200]


def mem_start_block(m, cap):
    """The "dds now" block: counts first, then as many inbox headers as fit under cap characters. 0 gives nothing."""
    if cap <= 0:
        return ""
    hs, age, _c = m.get_inbox()
    try:
        st, _a, _c2 = m.get_status()
    except Exception:  # noqa: BLE001
        st = None
    head = f"dds now (as of {int(age)}s ago): {len(hs)} unhandled in your inbox"
    tail = f". Your status: {_mem_status_text(st)[:200]}." if st is not None else "."
    room = cap - len(head) - len(tail)
    lines, used = [], 0
    for h in hs:
        ln = f" {h['id']} {h['from']} {h['kind']};"
        if used + len(ln) + 25 > room:
            break
        lines.append(ln)
        used += len(ln)
    more = len(hs) - len(lines)
    mid = (":" + "".join(lines) + (f" ... and {more} more" if more else "")) if lines or more else ""
    return (head + mid + tail)[:cap]


def mem_answer(args, cwd):
    """One `mem` lookup (args after "mem"): {"code", "out", "err"}. A memory hit makes no dds call."""
    t0 = time.perf_counter()
    m = _MEM["m"]
    what = args[0] if args else ""
    if m is None:
        return {"code": 1, "out": _mem_json(what, t0, 0, None, None, error="no memory in this session (no agent here)"), "err": ""}
    try:
        if what == "status":
            data, age, calls = m.get_status()
        elif what == "inbox":
            data, age, calls = m.get_inbox()
        elif what == "build-list":
            data, age, calls = m.get_tab("build")
            data = data[:MEM_ROWS_SHOWN]
        elif what == "steps" and len(args) >= 2:
            rows, age, calls = m.get_tab("steps")
            data = _mem_card_rows(rows, args[1])[:MEM_ROWS_SHOWN]
        elif what == "card" and len(args) >= 2:
            t = m.tabs["facts"]
            if "--from-memory" in args[2:] and not m.live:  # the one read that is never live; no gate passes this flag
                with m.lock:
                    rows, age, calls = list(t["rows"].values()), (round(time.time() - t["at"], 1) if t["at"] else None), 0
                data = _mem_card_rows(rows, args[1])[:MEM_ROWS_SHOWN]
                return {"code": 0, "out": _mem_json(what, t0, 0, age, data, partial=bool(t["partial"]), current=m.fresh(t["at"], t["ok"])), "err": ""}
            items, _c, calls, _p = m.page_all(ROWS_PATH, {"workbook_id": m.wb, "tab": dict(MEM_TABS)["facts"]}, "rows")
            data, age = _mem_card_rows([_mem_cells(r) for r in items if not r.get("deleted")], args[1])[:MEM_ROWS_SHOWN], 0.0
        elif what == "start":
            return {"code": 0, "out": mem_start_block(m, _mem_start_cap(cwd)), "err": ""}
        else:
            return {"code": 2, "out": _mem_json(what, t0, 0, None, None, error="usage: mem status | inbox | steps CARD | build-list | card CARD [--from-memory] | start"), "err": ""}
    except Exception as e:  # noqa: BLE001  a live read that failed: said, never a stale answer
        return {"code": 1, "out": _mem_json(what, t0, 0, None, None, error=f"{type(e).__name__}: {str(e)[:120]}"), "err": ""}
    return {"code": 0, "out": _mem_json(what, t0, calls, age, data), "err": ""}


def mem_inject(answer, raw):
    """T: add the headers of messages that arrived meanwhile to a tool hook's answer (the plugin's own additionalContext)."""
    m = _MEM["m"]
    try:
        if m is None or not (m.pending or m.open_headers()):
            return answer
        inp = json.loads(raw) if raw.strip() else {}
        event = inp.get("hook_event_name") if isinstance(inp, dict) else None
        if isinstance(inp, dict) and inp.get("agent_id"):  # XLI-1491: the main session only; a helper's call keeps the slot
            return answer
        if event not in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            return answer
        out = (answer.get("out") or "").strip()
        obj = json.loads(out) if out else {}
        if not isinstance(obj, dict):
            return answer
        now = time.time()
        hs = m.take_pending()
        for h in hs:
            h["shown_at"] = now
        have = {h["id"] for h in hs}
        hs = hs + [h for h in m.due_open(now) if h["id"] not in have]  # XLI-1491: every open message, at most once per 15 s each
        if not hs:
            return answer
        ctx = "; ".join(f"new message from {h['from']}, id {h['id']}, kind {h['kind']}" for h in hs)[:MEM_CONTEXT_MAX]
        hso = obj.get("hookSpecificOutput")
        hso = hso if isinstance(hso, dict) else {}
        hso.setdefault("hookEventName", event)
        old = hso.get("additionalContext")
        hso["additionalContext"] = (old + "\n" if isinstance(old, str) and old else "") + "datastash: " + ctx
        obj["hookSpecificOutput"] = hso
        return dict(answer, out=json.dumps(obj))
    except Exception:  # noqa: BLE001  never in a hook's way
        return answer


ANSWER_BLOCK = ("datastash: {n} message(s) to you are not answered: {ids}. Answer each now with a reply (ledger_inbox_send with "
                "reply_to set to its id, kind chatter or done, never fyi), or start its work with `datastash step CARD STEP --answers ID`. "
                "A read or a handled mark is not an answer.")


def answer_check_out(opens):
    """XLI-1491: the Stop hook's answer for these open messages: a block (headers only, never a body), or nothing."""
    if not opens:
        return ""
    ids = ", ".join(f"{h['id']} from {h['from']} ({h['kind']})" for h in opens[:20])
    return json.dumps({"decision": "block", "reason": ANSWER_BLOCK.format(n=len(opens), ids=ids)})


def answer_check_answer(m):
    """XLI-1491: the host's answer to `hookc answer-check`: block while an open message exists AND this host read dds in
    the last MEM_FRESH seconds; dds unreachable (or no memory): never block (the server sweep still escalates)."""
    try:
        if m is None or not m.fresh(m.inbox_at, m.inbox_ok):
            return {"code": 0, "out": "", "err": ""}
        return {"code": 0, "out": answer_check_out(m.open_headers()), "err": ""}
    except Exception:  # noqa: BLE001  never in the way of a turn's end
        return {"code": 0, "out": "", "err": ""}


def cmd_answer_check(_args):
    """`datastash answer-check` (the Stop hook when no host answers): one live inbox read; blocks while a message is open."""
    try:
        _hook_raw = sys.stdin.read() if sys.stdin is not None and not sys.stdin.isatty() else ""
        m = _mem_make()
        if m is None:
            return 0
        items, _cur, _n, _p = m.page_all(INBOX_PATH, {"workbook_id": m.wb}, "messages")
        out = answer_check_out([h for h in map(_mem_header, items) if h["id"] is not None and h["open"]])
        if out:
            sys.stdout.write(out)
            sys.stdout.flush()
    except Exception:  # noqa: BLE001  can't read dds: never block
        pass
    return 0


def one_shot_stop(inp):
    """XLI-1488: True at the Stop of a `claude -p` run that is not a stream host (--input-format, --sdk-url, read over
    every argument of the process, not the capped flag list). Anything unread: False (the listener stays)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "Stop" or inp.get("stop_hook_active"):
        return False
    try:
        c = next((x for x in process_chain() or [] if _is_cc(x)), None)
        if not (c and c.get("headless")):
            return False
        row = _proc_row(c.get("pid"))
        args = row[2] if row else (c.get("flags") or []) if len(c.get("flags") or []) < 16 else None
        return args is not None and not any(a.split("=", 1)[0] in ("--input-format", "--sdk-url") for a in args)
    except Exception:  # noqa: BLE001  never in a hook's way
        return False
