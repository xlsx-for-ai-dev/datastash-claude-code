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
