def _sid(inp):
    sid = inp.get("session_id") if isinstance(inp, dict) else None
    return sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None


def _start_lock_file():
    return os.path.join(CONF, "login.start.lock")


def _poll_lock_file():
    return os.path.join(CONF, "login.poll.lock")


def _start_state_file():
    return os.path.join(STATE, "login-start.json")  # when a start last failed and datastash's Retry-After; never a code


def _signed_out_mark(sid):
    return os.path.join(STATE, f"signed-out-start-sid-{sid}")


def _try_lock(path, wait=0.0):
    """An open file descriptor holding an exclusive lock on path, or None (held elsewhere past wait, or no file locks)."""
    if fcntl is None:
        return None
    try:
        ensure_dirs()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        return None
    end = time.time() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.time() >= end:
                os.close(fd)
                return None
            time.sleep(0.1)


def _unlock(fd):
    if fd is None:
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    os.close(fd)


def _login_recorded():
    """A login is recorded on this computer (cheap: one small file; no keychain call, no token)."""
    return read_json(LOGIN_FILE, {}).get("store") in ("keychain", "file")
