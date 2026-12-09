def waits_read_asks(agent, key, pages=WAITS_TIMELINE_PAGES):
    """Read the agent's own event log after the last read: each of its own asks opened (ask_opened) and answered by the
    person (answer_given), by ask instance, at datastash's own times. Only kinds, times and ids are kept."""
    s = agent["slug"]
    st = _waits_read(s)
    since = st.get("seq") if isinstance(st.get("seq"), int) and not isinstance(st.get("seq"), bool) else 0
    opened, answered = {}, {}
    for _ in range(pages):
        q = urllib.parse.urlencode({"workbook_id": agent["workbook_id"], "since_sequence": since})
        body = api_json("GET", AGENT_EVENTS_PATH + "?" + q, key, timeout=30)
        evs = body.get("events") if isinstance(body, dict) else None
        if not isinstance(evs, list):
            break
        for e in evs:
            if not isinstance(e, dict):
                continue
            corr, at = e.get("correlation_id"), _when(e.get("at"))
            if not isinstance(corr, str) or not re.fullmatch(ANSWER_ID_RE, corr) or at is None:
                continue
            if e.get("kind") == "ask_opened" and e.get("mine") is True:
                opened.setdefault(corr.lower(), at)
            elif e.get("kind") == "answer_given":
                answered.setdefault(corr.lower(), at)
        last = body.get("last_sequence")
        if isinstance(last, int) and not isinstance(last, bool) and last > since:
            since = last
        if not body.get("more"):
            break

    def fn(st):
        asks = st["asks"]
        for k, at in opened.items():
            asks.setdefault(k, at)
        for k, at in answered.items():
            if k in asks:
                _waits_add(st, s, "ask", asks.pop(k), at, rid=f"ask-{k}")
        cut = time.time() - WAITS_KEEP
        st["asks"] = {k: v for k, v in asks.items() if _waits_num(v) and v >= cut}
        st["seq"] = since
        return True

    _waits_update(s, fn)
    return len(answered)


def waits_send(agent, key):
    """Send the rows not sent yet to the agent's own tab, then the day totals of the days they touch. A private agent's
    rows stay on this computer. Answers how many rows went."""
    s = agent["slug"]
    if is_person(agent) or agent.get("via") or not shares_from(agent):
        return 0
    try:
        waits_read_asks(agent, key)
    except (ApiError, OSError, ValueError, httpclient.HTTPException) as e:
        log(s, f"waits: ask times not read ({type(e).__name__})")
    st = _waits_read(s)
    mark = st.get("sent_to") if isinstance(st.get("sent_to"), int) and not isinstance(st.get("sent_to"), bool) else 0
    try:
        if mark > os.path.getsize(_waits_rows_path(s)):
            mark = 0  # the rows file was replaced: everything in it goes again (the tab's key keeps one row each)
    except OSError:
        return 0
    todo, end = waits_rows(s, mark)
    if not todo:
        return 0
    name = _clean(agent.get("name"), 64) or s
    wb = agent["workbook_id"]
    made = st.get("tabs") if isinstance(st.get("tabs"), list) else []
    for tab in (WAITS_TAB.format(name=name), WAITS_DAY_TAB.format(name=name)):
        if tab not in made:
            _waits_tab(agent, key, tab)
            made.append(tab)
    _waits_update(s, lambda st: st.update(tabs=made[-10:]) or True)
    cells = [{"key": r["key"], "label": WAITS_LABEL_WORDS.get(r["label"], r["label"]), "start": _iso(r["start"]),
              "end": _iso(r["end"]), "seconds": r["seconds"], "dds": r.get("dds") or "on"} for r in todo]
    for i in range(0, len(cells), WAITS_PAGE):
        is_err, body = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": wb, "tab": WAITS_TAB.format(name=name),
                                                            "rows": cells[i:i + WAITS_PAGE], "key": "key"}, timeout=60)
        if is_err:
            raise ApiError(400, body if isinstance(body, dict) else {})
    days = waits_by_day(waits_rows(s)[0])
    touched = set()
    for r in todo:  # every UTC day a wait touches, the days between its start and end too
        t = int(r["start"] // 86400)
        while t <= int(r["end"] // 86400):
            touched.add(_waits_day(t * 86400))
            t += 1
    drows = []
    for d in sorted(touched):
        on, off, both = (int(round(days.get(d, {}).get(m, 0))) for m in ("on", "off", "all"))
        drows.append({"key": d, "day": d, "waited_seconds": both, "dds_on_seconds": on, "dds_off_seconds": off,
                      "waited_hours": round(both / 3600, 2)})
    if drows:
        is_err, body = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": wb, "tab": WAITS_DAY_TAB.format(name=name),
                                                            "rows": drows, "key": "key"}, timeout=60)
        if is_err:
            raise ApiError(400, body if isinstance(body, dict) else {})
    def fn(st):
        st["sent_to"] = end
        return True

    _waits_update(s, fn)
    waits_compact(s)
    return len(todo)


WAITS_COMPACT_BYTES = 2 * 1024 * 1024


def _waits_tab(agent, key, tab):
    """The tab keyed by its key column, made once (one that is there already stays as it is)."""
    try:
        api_json("POST", "/api/v1/agent/tabs", key, body={"workbook_id": agent["workbook_id"], "name": tab,
                                                          "key_column": "key", "columns": [{"name": "key", "type": "text"}]},
                 timeout=30)
    except ApiError as e:
        if e.status != 409:
            raise


def waits_compact(s, now=None):
    """Once the rows file is big, rows older than WAITS_KEEP that were sent are dropped from this computer (the tab keeps
    them). Under the waits lock, so no row is lost to a hook writing meanwhile."""
    now = time.time() if now is None else now
    try:
        if os.path.getsize(_waits_rows_path(s)) < WAITS_COMPACT_BYTES:
            return False
    except OSError:
        return False

    def fn(st):
        mark = st.get("sent_to") if isinstance(st.get("sent_to"), int) else 0
        with open(_waits_rows_path(s), "rb") as f:
            whole = f.read()
        head, tail = whole[:mark], whole[mark:]
        keep = [r for r in waits_rows_from(head) if r["end"] >= now - WAITS_KEEP]
        text = "".join(json.dumps(r) + "\n" for r in keep).encode("utf-8")
        tmp = _waits_rows_path(s) + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(text + tail)
        os.replace(tmp, _waits_rows_path(s))
        st["sent_to"] = len(text)
        return True

    _waits_update(s, fn)
    return True


def waits_rows_from(data):
    """The rows in data (whole lines of the rows file); a line that does not read as a row is skipped."""
    out = []
    for line in data.split(b"\n"):
        try:
            r = json.loads(line.decode("utf-8")) if line.strip() else None
        except ValueError:
            continue
        if isinstance(r, dict) and _waits_num(r.get("start")) and _waits_num(r.get("end")) and isinstance(r.get("key"), str):
            out.append(r)
    return out


def waits_sender(agent, live, stop):
    """The listener's send (hook or watch): soon after it starts (a listener that a wake ends quickly still sends), then
    about every WAITS_SEND_EVERY; each send also reads the ask times."""
    s = agent["slug"]
    first = [True]

    def gap():
        if first[0]:
            first[0] = False
            return max(0.0, WAITS_FIRST_SEND) * random.uniform(0.8, 1.2)
        return WAITS_SEND_EVERY * random.uniform(0.9, 1.1)

    while not stop.wait(gap()):
        key = live.get("key") if live is not None else None
        if not key:
            continue
        try:
            n = waits_send(agent, key)
            if n:
                log(s, f"waits: sent {n} measured wait rows")
        except Exception as e:  # noqa: BLE001  never in the listener's way; the rows stay and go next time
            log(s, f"waits: not sent ({type(e).__name__})")


def start_waits_sender(agent, live, stop):
    if WAITS_SEND_EVERY <= 0 or is_person(agent) or agent.get("via"):
        return None
    try:
        threading.Thread(target=waits_sender, args=(agent, live, stop), daemon=True, name="datastash-waits").start()
    except Exception:  # noqa: BLE001
        return None
    return stop
