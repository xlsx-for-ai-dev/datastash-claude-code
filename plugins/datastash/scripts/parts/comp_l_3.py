def _copy_fresh(workbook_id):
    """True when the shared local copy was refreshed (successfully) less than STATUS_SHARED_SKIP seconds ago."""
    c = read_status_cache(workbook_id)
    return c is not None and time.time() - c["fetched_at"] < STATUS_SHARED_SKIP and not (
        c.get("failed_at") and c["failed_at"] > c["fetched_at"])


def _poke_mtime():
    try:
        return os.stat(STATUS_POKE_PATH).st_mtime
    except OSError:
        return 0.0


def status_poke():
    """XLI-473: ask this computer's status refreshers to read the list now (local only; never raises)."""
    try:
        ensure_dirs()
        write_private(STATUS_POKE_PATH, str(time.time()))
    except Exception:  # noqa: BLE001
        pass


def _refresh_wait(wake, pause, poked):
    """Waits up to pause for the listener's wake (True) or a new poke (poked[0] moves on; False), else False."""
    end = time.time() + pause
    while True:
        left = end - time.time()
        if left <= 0:
            return False
        if wake.wait(min(left, STATUS_POKE_CHECK_SECONDS)):
            return True
        m = _poke_mtime()
        if m > poked[0]:
            poked[0] = m
            return False


def status_refresher(sess, wake, stop=None, live=None):
    """Refresh the local copy at once when wake is set (the listener saw something new) or the person asked for the
    status here (a poke), else every ~STATUS_IDLE_REFRESH_SECONDS for an agent (XLI-473; it was every minute) and every
    ~STATUS_REFRESH_SECONDS for the person's own listener. Quiet: one log line per kind of failure, a long pause while
    the server has no status door. After a good refresh, this agent's status that never got sent (offline) is sent
    again."""
    s = sess["slug"]
    last_err = None
    woken = False
    period = STATUS_REFRESH_SECONDS if is_person(sess) else max(STATUS_REFRESH_SECONDS, STATUS_IDLE_REFRESH_SECONDS)
    poked = [_poke_mtime()]
    while stop is None or not stop.is_set():
        pause = period * random.uniform(0.9, 1.1)
        if live is not None and not live.get("key"):
            # XLI-374: the listener is parked (key refused or missing) or has not polled yet: no status read and no
            # resend, so a dead key is never sent. It goes on once the listener goes on with a live key.
            woken = False
            look = min(STATUS_REFRESH_SECONDS * random.uniform(0.9, 1.1), PARK_CHECK_SECONDS)
            if stop is not None:
                stop.wait(look)
            else:
                time.sleep(look)
            continue
        if keep_state() != "yes" or not shares_from(sess) or (not woken and _copy_fresh(sess["workbook_id"])):
            # status off on this computer (nothing is read or sent), a private agent (XLI-328 card 3: its own rows never
            # land in the copy other agents here read), or another session refreshed the shared copy
            woken = _refresh_wait(wake, pause, poked)
            wake.clear()
            continue
        try:
            fetch_status(sess, timeout=20)
            last_err = None
        except ApiError as e:
            err = f"HTTP {e.status} {_code(e)}"
            if e.status == 404:
                pause = STATUS_NOT_FOUND_PAUSE
            elif e.status == 401:
                pause = max(pause, 300)
        except Exception as e:  # never stops the listener
            err = f"network {type(e).__name__}"
        else:
            err = None
            if not is_person(sess):
                try:
                    resend_unsent(s)
                except Exception as e:
                    log(s, f"status resend: {type(e).__name__}")
        if err is not None and err != last_err:
            log(s, f"status refresh: {err}")
            last_err = err
        woken = _refresh_wait(wake, pause, poked)
        wake.clear()


def _sent_path(s):
    return os.path.join(STATE, f"status-sent-{s}.json")


def resend_unsent(s):
    """The outbox's newest status was never sent (offline, or retries ran out): send it again, at most every
    STATUS_RESEND_EVERY seconds, with the same seq (a newer write replaces it)."""
    out = read_json(_outbox_path(s), None)
    if not out or not isinstance(out.get("seq"), str) or not out.get("consent"):
        return False
    sent = read_json(_sent_path(s), {})
    if sent.get("seq") == out["seq"]:
        return False
    if _num_ok(sent.get("tried_at")) and time.time() - sent["tried_at"] < STATUS_RESEND_EVERY:
        return False
    write_private(_sent_path(s), json.dumps({"seq": sent.get("seq"), "tried_at": time.time()}))
    spawn_detached([sys.executable, os.path.abspath(__file__), "status-send", s, out["seq"]],
                   out.get("here") if isinstance(out.get("here"), str) and os.path.isdir(out["here"]) else CONF)
    return True


def start_status_refresher(sess, live=None, stop=None):
    """A daemon thread beside the listener; returns the Event that asks it to refresh now (None when switched off).
    live: the listener's live key holder; while it holds no key the thread reads and sends nothing."""
    if STATUS_REFRESH_SECONDS <= 0:
        return None
    wake = threading.Event()
    threading.Thread(target=status_refresher, args=(sess, wake, stop, live), daemon=True).start()
    return wake
