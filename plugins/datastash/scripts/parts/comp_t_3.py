def _folder_status_sess(here, me):
    """XLI-613: this folder's agent on the computer's sign-in, as a status-list session ({slug, name, computer, sid,
    workbook_id}), or None. Its workbook is the newest local copy's (no network); with none, fetch_status asks datastash."""
    fa = folder_agent_here(here, me)
    if fa is None:
        return None
    return dict(fa, sid=me.get("sid") if isinstance(me, dict) else None, workbook_id=_newest_copy_wb())


STATUS_MAX_PAGES = 10000  # a guard against a server that never stops answering next_cursor (not a data limit)


def _utc_offset_minutes():
    """This machine's offset from UTC now, in minutes east (XLI-359: the person's day for the morning line)."""
    try:
        return int(time.localtime().tm_gmtoff // 60)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def _status_page(path, key, wb, cursor, timeout, asked=False):
    q = {"workbook_id": wb}
    if asked:
        q["asked"] = "1"  # XLI-359: someone asked for this read (the background refresh never says so)
    if cursor is not None:
        q["cursor"] = cursor
    elif path == PERSON_STATUS_PATH and _utc_offset_minutes() is not None:
        q["utc_offset"] = str(_utc_offset_minutes())  # XLI-359: the first page carries the morning lines in this day
    _status, _ctype, text = http("GET", path + "?" + urllib.parse.urlencode(q), key=key, timeout=timeout)
    try:
        body = json.loads(text)
    except ValueError:
        raise ApiError(_status, {"error": "not_json"})
    if not isinstance(body, dict):
        raise ApiError(_status, {"error": "not_json"})
    return body


def fetch_status(sess, timeout=10, asked=False):
    """Every agent's status in sess's agent workbook (XLI-332: a page at a time, following next_cursor to the end);
    saves the local copy only after a whole walk and returns it. A failure partway keeps the old copy and marks it."""
    key, path = _status_cred(sess)
    if key is None:
        raise ApiError(401, {"error": "no_key"})
    if not sess.get("workbook_id") and isinstance(key, ComputerCall):  # XLI-613: the account's agent workbook, asked once
        sess["workbook_id"] = computer_workbook(key)
        if not sess["workbook_id"]:
            raise ApiError(503, {"error": "no_agent_workbook"})
    wb = sess["workbook_id"]
    rows, cursor, restarted, seq = [], None, False, None
    morning = _KEEP_MORNING if path != PERSON_STATUS_PATH else None
    changed = _KEEP_MORNING if path != PERSON_STATUS_PATH else None
    listening = _KEEP_MORNING if path != PERSON_STATUS_PATH else None
    person_asks = _KEEP_MORNING
    try:
        for _ in range(STATUS_MAX_PAGES):
            body = _status_page(path, key, wb, cursor, timeout, asked)
            if cursor is None and path == PERSON_STATUS_PATH:
                morning = body.get("morning")
                changed = body.get("changed")  # XLI-306: "Changed in the last hour", the person's first page only
                listening = norm_listening(body)  # XLI-375 P2: waiting for the OK, and not listening
                person_asks = norm_person_asks(body)  # XLI-388: hand-off and stuck asks, defaults taken
                person_asks = [] if person_asks is None else person_asks  # the person's read: none now means none
            if cursor is not None and body.get("note") and not restarted:
                # the server could not read our cursor and served page 1 again: start the walk over, once
                restarted, rows, cursor = True, [], None
                body = _status_page(path, key, wb, None, timeout, asked)
            elif cursor is not None and body.get("note"):
                raise ApiError(200, {"error": "cursor_restart"})
            if seq is None and _num_ok(body.get("seq")):
                seq = body["seq"]
            rows += _status_rows(body)
            nxt = body.get("next_cursor")
            if not isinstance(nxt, str) or not nxt:
                break
            cursor = nxt
        else:
            raise ApiError(200, {"error": "too_many_pages"})
    except ApiError as e:
        if e.status == 404:
            note_door(False)
        note_refresh_failed(wb)
        raise
    except Exception:
        note_refresh_failed(wb)
        raise
    note_door(True)
    # Addendum 6 N2: a `keep` value in this reply is ignored. Until the site has a person-only action that sets it (never
    # an agent key, the sync tool or anything an agent can call), only the person's typed words here turn keeping on.
    return save_status_cache(wb, rows, time.time(), morning=morning, changed=changed, listening=listening,
                             person_asks=person_asks)
