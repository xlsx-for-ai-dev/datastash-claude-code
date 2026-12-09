def _folder_check_counts(fa, project, me, out):
    """XLI-624: the SessionStart check's line for this folder's agent on the computer's sign-in (in a helper thread): its
    agent workbook (one connector call) and its inbox count, read as this folder (the sign-in plus the folder and session
    headers, as its listener reads), never with a key. Sets out["ctx"], and out["agent"] and out["ids"] (to mark
    announced once the line is printed)."""
    name = disp(fa["name"])
    try:
        call = ComputerCall(project, me.get("sid") if isinstance(me, dict) else None)
        wb = computer_workbook(call)
        if wb is None:
            out["ctx"] = (f'{NOTE}: agent "{name}" (this folder\'s agent): its agent workbook is not known yet; counts '
                          "unknown. The listener wakes this session when a message comes.")
            return
        agent = dict(fa, workbook_id=wb)
        ex, t_ex = {}, time.time()  # XLI-615: the held-card line and the remembered facts, as a keyed agent's start
        t_extras = threading.Thread(target=session_extras, args=(agent, call, project, ex), daemon=True)
        t_extras.start()
        done = catch_up(agent, call, CHECK_BUDGET_SECONDS)
        ids, n = unannounced(agent)
        more = "" if done else " (still counting; there may be more)"
        ctx = (f'{NOTE}: agent "{name}" (this folder\'s agent on this computer\'s sign-in, workbook {disp(wb)}): '
               f"{what(agent, n)}{more}.")
        if n:
            ctx += " " + inbox_pointer(agent)
        t_extras.join(max(0.0, t_ex + HELD_TIMEOUT - time.time()))
        for line in ex.get("lines") or []:
            ctx += " " + line
        out["agent"], out["ids"] = agent, ids
    except ApiError as e:
        ctx = f'{NOTE}: agent "{name}" (this folder\'s agent): inbox check failed (HTTP {e.status}); counts unknown.'
        log(fa["slug"], f"check: HTTP {e.status} {_code(e)}")
    except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        ctx = f'{NOTE}: agent "{name}" (this folder\'s agent): inbox check could not reach datastash; counts unknown.'
        log(fa["slug"], f"check: network {type(e).__name__}")
    out["ctx"] = ctx


def _code(e):
    """The server's error code, reduced to a safe token for the log."""
    c = e.body.get("error") or e.body.get("code") or ""
    return re.sub(r"[^A-Za-z0-9_\-]", "", str(c))[:40]


def _session_pid():
    """The Claude Code process this hook belongs to: the nearest ancestor named claude, else the parent."""
    pid = os.getppid()
    first = pid
    for _ in range(8):
        if pid <= 1:
            break
        try:
            out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        if not out:
            break
        parts = out.split(None, 1)
        comm = parts[1] if len(parts) > 1 else ""
        if "claude" in os.path.basename(comm).lower():
            return pid
        try:
            pid = int(parts[0])
        except ValueError:
            break
    return first


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError as e:
        return e.errno == errno.EPERM


def _take_listener_lock(s, session_id):
    """Hold the per-agent listener lock for this process's life; None when another listener has it."""
    ensure_dirs()
    fd = os.open(lock_path(s), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    # P2 add (EPM LOW): the holder's start time too, so a reused pid is never taken for it
    rec = {"pid": os.getpid(), "start": _proc_start(os.getpid()), "session_id": session_id, "since": int(time.time())}
    if _LISTEN_PARENT:  # XLI-374 (11-24): the holder's Claude Code process, so a standby can tell a live session's turn
        rec["parent"], rec["parent_start"] = _LISTEN_PARENT[0], _LISTEN_PARENT[1]
    os.write(fd, json.dumps(rec).encode())
    return fd
