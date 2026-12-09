_KEEP_MORNING = object()  # an agent key's read has no morning lines: the copy keeps the person's last ones


def save_status_cache(workbook_id, rows, fetched_at, merge=True, morning=_KEEP_MORNING, changed=_KEEP_MORNING,
                      listening=_KEEP_MORNING, person_asks=_KEEP_MORNING):
    ensure_dirs()
    with StateLock(f"status-{_wb_tag(workbook_id)}"):
        old = read_status_cache(workbook_id)
        if merge and old:
            rows = _merge_rows(old["agents"], rows)
        c = {"workbook_id": workbook_id, "fetched_at": fetched_at, "agents": rows, "failed_at": None}
        if morning is _KEEP_MORNING:
            morning = (old or {}).get("morning")
            asked = (old or {}).get("morning_asked")
        else:
            asked = _today()  # XLI-375 MEDIUM: the person's read: the server's answer for today (lines or none) is here
        if _morning_ok(morning):
            c["morning"] = {"day": morning["day"], "lines": list(morning["lines"])}
        if _day_ok(asked):
            c["morning_asked"] = asked
        if changed is _KEEP_MORNING:
            changed = (old or {}).get("changed")  # an agent key's read has no changed block: keep the person's last
        elif _changed_ok(changed):
            changed = {"head": changed["head"], "lines": list(changed["lines"]),
                       "at": changed["at"] if _num_ok(changed.get("at")) else fetched_at}
        if _changed_ok(changed):
            c["changed"] = changed
        if listening is _KEEP_MORNING:
            listening = (old or {}).get("listening")  # an agent key's read has no lists: keep the person's last
        if isinstance(listening, dict):
            c["listening"] = listening
        if person_asks is _KEEP_MORNING or person_asks is None:
            person_asks = _person_asks_of(old)  # XLI-388: an agent key's read has none: keep the person's last
        if person_asks:
            c["person_asks"] = person_asks
        write_private(status_cache_path(workbook_id), json.dumps(c))
    return c


def note_refresh_failed(workbook_id):
    """The last refresh failed: say so beside the copy, so its age is never shown as fresh."""
    try:
        with StateLock(f"status-{_wb_tag(workbook_id)}"):
            c = read_status_cache(workbook_id)
            if c is not None:
                c["failed_at"] = time.time()
                write_private(status_cache_path(workbook_id), json.dumps(c))
    except OSError:
        pass


def put_own_row(workbook_id, row):
    """This machine's own write goes into the local copy at once (before it is sent)."""
    ensure_dirs()
    with StateLock(f"status-{_wb_tag(workbook_id)}"):
        old = read_status_cache(workbook_id) or {"agents": [], "fetched_at": 0, "failed_at": None}
        rows = [r for r in old["agents"] if _row_key(r) != _row_key(row)] + [row]
        c = {"workbook_id": workbook_id, "fetched_at": old["fetched_at"], "agents": rows, "failed_at": old.get("failed_at")}
        if _morning_ok(old.get("morning")):
            c["morning"] = old["morning"]
        if _day_ok(old.get("morning_asked")):
            c["morning_asked"] = old["morning_asked"]
        if isinstance(old.get("listening"), dict):
            c["listening"] = old["listening"]
        if _person_asks_of(old):
            c["person_asks"] = _person_asks_of(old)  # XLI-388
        write_private(status_cache_path(workbook_id), json.dumps(c))


# --- the status door (404 until the server builder lands it)

def door_missing():
    """True while the last status call answered 404 (the door is not on the server yet). Cleared by any success."""
    return _num_ok(read_json(DOOR_PATH, {}).get("missing_at"))


def note_door(found):
    try:
        if found:
            if os.path.exists(DOOR_PATH):
                _drop(DOOR_PATH)
        elif not door_missing():
            ensure_dirs()
            write_private(DOOR_PATH, json.dumps({"missing_at": time.time()}))
    except OSError:
        pass
