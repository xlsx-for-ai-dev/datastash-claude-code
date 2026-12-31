import contextlib
import struct


def cmd_listen(_args, printer=None, forced=None):
    """Background hook (async + asyncRewake). Long-polls the inbox; exit 2 wakes the session when new items arrive.
    With printer (the watch command), prints a line per wake instead and keeps going.
    Pacing: a burst of arrivals is gathered into one wake, and wakes are at least WAKE_MIN_SECONDS apart (the time of
    the last wake is kept in the state, so a listener restarted by the Stop hook keeps the same pace).
    XLI-374 (11-24): a hook listener that hits a fault it does not know starts over after a backoff (while its session
    runs) instead of ending with nobody to restart it."""
    inp = hook_input() if printer is None else {}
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
    return {"code": code, "out": out.getvalue(), "err": err.getvalue()}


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
        if req.get("v") != PLUGIN_VERSION or req.get("args") != ["agent-tool"]:
            conn.sendall(json.dumps({"mismatch": True}).encode())  # another release: the hook starts in full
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
