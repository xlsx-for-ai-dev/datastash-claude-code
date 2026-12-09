def _start_blocked(hook):
    st = read_json(_start_state_file(), {})
    now = time.time()
    if _num_ok(st.get("retry_until")) and st["retry_until"] > now:
        return True
    return bool(hook) and _num_ok(st.get("failed_at")) and now - st["failed_at"] < START_FAIL_GAP


def _note_start_failure(retry_after=None):
    try:
        ensure_dirs()
        st = {"failed_at": int(time.time())}
        if retry_after:
            st["retry_until"] = int(time.time()) + max(30, min(int(retry_after), 3600))
        write_private(_start_state_file(), json.dumps(st))
    except (OSError, ValueError, TypeError):
        pass


def _spawn_poller():
    try:
        subprocess.Popen([sys.executable, os.path.realpath(__file__), "login", "--poll"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def _ensure_poller():
    """Starts the background poll for the waiting code unless one already runs (it holds login.poll.lock)."""
    fd = _try_lock(_poll_lock_file())
    if fd is None and fcntl is not None:
        return True  # a poll is running
    _unlock(fd)
    return _spawn_poller()


def _hook_browser(url):
    """Hooks open the person's browser by themselves at most once a day (never a terminal browser); True when opened."""
    mark = os.path.join(STATE, "login-browser.json")
    last = read_json(mark, {}).get("at")
    if _num_ok(last) and time.time() - last < BROWSER_EVERY:
        return False
    if not _open_browser(url):
        return False
    try:
        write_private(mark, json.dumps({"at": int(time.time())}))
    except OSError:
        pass
    return True
