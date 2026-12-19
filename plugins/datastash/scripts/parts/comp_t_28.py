# XLI-1172e (XLI-1172 cut 2b card B, behind dogfood_on("process-steps")): the motion evaluator and the tool facts. Every rule
# comes from the "Motions" tab of the agent's workbook (path "owner-ask"; machine columns fact_tab, fact_match, link, when); no
# motion id, step word or tool name is coded here. Each ask (the background run of owner_post) writes one "Motion checks" row per
# required motion {check_id, ask_id, motion_id, order, proven yes/no/cant-tell, week}; a mode "flag" miss also writes a "Rule
# trips" row. "block" counts only for a motion id on the hardened list (process-rules.json, empty today): otherwise it is a flag
# plus a cant-tell trip. A PostToolUse of a tool a Motions row matches writes one "Tool facts" row {fact_id, tool, workbook_id,
# tab, scope, at}: the tool name, a workbook id and a tab NAME only, never input or row data. Motions are cached 10 minutes in
# private state; each fact tab is read once per ask with a 2 s cap. A tab or column the workbook lacks writes nothing; fails open.
MOTIONS_TAB, CHECKS_TAB, FACTS_TAB = "Motions", "Motion checks", "Tool facts"
MOTIONS_CACHE_FILE = "motions-cache.json"
MOTIONS_OFF_FILE = "motions-off.json"  # a local "off until": the flag is off or there is no folder agent (no call for 10 minutes)
MOTIONS_TTL = 600
MOTIONS_CAP = 2.0
MOTIONS_PATH = "owner-ask"
MOTION_COLS = ("motion_id", "path", "order", "required", "mode", "fact_tab", "fact_match", "link", "when")
MOTION_TIMES = ("at", "started", "ended", "date")


def _mot_cells(r):
    return r.get("cells") if isinstance(r, dict) and not r.get("deleted") and isinstance(r.get("cells"), dict) else None


def _mot_cached():
    """The cached Motions rows (no call), or None when there is no cache or it is older than 10 minutes."""
    p = os.path.join(STATE, MOTIONS_CACHE_FILE)
    kept = read_json(p, None) if os.path.exists(p) else None
    if isinstance(kept, dict) and isinstance(kept.get("rows"), list) and isinstance(kept.get("at"), (int, float)) \
            and time.time() - kept["at"] < MOTIONS_TTL:
        return kept
    return None


def _mot_off():
    """True while the local off mark is under 10 minutes old (no call)."""
    p = os.path.join(STATE, MOTIONS_OFF_FILE)
    kept = read_json(p, None) if os.path.exists(p) else None
    return isinstance(kept, dict) and isinstance(kept.get("at"), (int, float)) and 0 <= time.time() - kept["at"] < MOTIONS_TTL


def _mot_flag():
    """The flag, asked with the 2 s cap (a slower answer counts as off for now)."""
    import threading
    got = []
    t = threading.Thread(target=lambda: got.append(bool(dogfood_on(HELPER_FEATURE))), daemon=True)
    t.start()
    t.join(MOTIONS_CAP)
    return bool(got and got[0])


def motions_load(agent, key):
    """The Motions rows (the cache, else one read). [] when the tab can't be read: nothing is checked."""
    kept = _mot_cached()
    if kept is not None and kept.get("wb") == agent["workbook_id"]:
        return kept["rows"]
    rows = []
    try:
        for r in all_tab_rows(key, agent["workbook_id"], MOTIONS_TAB, MOTIONS_CAP, time.time() + MOTIONS_CAP) or []:
            c = _mot_cells(r)
            if c and isinstance(c.get("motion_id"), str):
                rows.append({k: c.get(k) for k in MOTION_COLS})
    except Exception:  # noqa: BLE001  can't read: the cache says so for the 10 minutes, nothing is checked
        pass
    ensure_dirs()
    write_private(os.path.join(STATE, MOTIONS_CACHE_FILE), json.dumps({"wb": agent["workbook_id"], "at": time.time(), "rows": rows}))
    return rows


def _mot_expr(m):
    e = m.get("fact_match")
    return json.loads(e) if isinstance(e, str) else e


def _mot_test(e, c):
    op, a = next(iter(e.items()))
    if op in ("and", "or"):
        rs = [_mot_test(x, c) for x in a]
        return all(rs) if op == "and" else any(rs)
    s, v = ("" if c.get(a[0]) is None else str(c.get(a[0]))), str(a[1])
    if op == "gt":
        try:
            return float(s) > float(v)
        except ValueError:
            return False
    if op not in ("eq", "ne", "contains"):
        raise ValueError("unknown operator")
    return s == v if op == "eq" else s != v if op == "ne" else v.lower() in s.lower()


def _mot_time(v):
    import calendar
    try:
        s = str(v)
        return calendar.timegm(time.strptime(s[:19].replace(" ", "T"), "%Y-%m-%dT%H:%M:%S") if len(s) > 10 else time.strptime(s[:10], "%Y-%m-%d"))
    except (ValueError, OverflowError):
        return None


def _mot_cols(e):
    """The column names a fact_match expression reads."""
    op, a = next(iter(e.items()))
    return {k for x in a for k in _mot_cols(x)} if op in ("and", "or") else {str(a[0])}


def _mot_ids(s):
    return {x for x in re.split(r"[,\s]+", str(s or "")) if x}


def _mot_linked(link, ask, c):
    if link == "ask_id":
        return c.get("ask_id") == ask["ask_id"]
    if link in ("card", "scope"):
        return bool(_mot_ids(ask.get("scope")) & _mot_ids(c.get("card") or c.get("scope")))
    raise ValueError("unknown link")


def _mot_steps(agent, key):
    """The step words Motions rows name on "Card steps" (so a new motion's step word needs no release)."""
    words = set()

    def walk(e):
        for op, a in e.items():
            if op in ("and", "or"):
                for x in a:
                    walk(x)
            elif op == "eq" and a[0] == "step":
                words.add(str(a[1]))
    for m in motions_load(agent, key):
        try:
            if m.get("fact_tab") == STEP_TAB_DEFAULT:
                walk(_mot_expr(m))
        except Exception:  # noqa: BLE001
            pass
    return words


def motions_check(agent, key, ask, stage="ask"):
    """One Motion checks row per required owner-ask motion for this ask, plus the flag trips. Never raises on a refused tab.
    stage "ask": every motion (an after-answer one is cant-tell: no answer yet). "answer" (his decision is recorded) and "next"
    (his next ask): only the after-answer motions, again, by the same check_id, read from the real fact tab rows; a fact must be
    at or after the ask. At the answer a miss stays cant-tell (a later write may still come); at the next ask it is no, unless
    every linked row leaves a matched column blank (not recorded yet: cant-tell)."""
    ms = [m for m in motions_load(agent, key) if m.get("path") == MOTIONS_PATH and m.get("required") in (True, "true", "TRUE", "yes")]
    if stage != "ask":
        ms = [m for m in ms if str(m.get("when") or "").strip().lower() == "after answer"]
    if not ms:
        return
    ms.sort(key=lambda m: float(m["order"]) if str(m.get("order")).replace(".", "", 1).isdigit() else 999)
    at, tabs = _mot_time(ask.get("at")) or time.time(), {}

    def facts(tab, link):
        if stage == "ask" and tab == OWNER_ASKS_TAB and link == "ask_id":
            return [ask]  # the in-memory shortcut, at ask time only; after the answer the real row is read
        if tab not in tabs:
            try:
                got = all_tab_rows(key, agent["workbook_id"], tab, MOTIONS_CAP, time.time() + MOTIONS_CAP)
                tabs[tab] = None if got is None else [c for c in map(_mot_cells, got) if c]
            except Exception:  # noqa: BLE001
                tabs[tab] = None
        return tabs[tab]

    def prove(m):
        tab, link, when = str(m.get("fact_tab") or "").strip(), str(m.get("link") or "").strip(), str(m.get("when") or "").strip().lower()
        try:
            if not (tab and m.get("fact_match") and link and when in ("any", "before ask", "after answer")) \
                    or (when == "after answer" and stage == "ask"):
                return "cant-tell"  # blank machine columns, or an after-answer motion (no answer yet)
            expr, src = _mot_expr(m), facts(tab, link)
            if src is None:
                return "cant-tell"
            cols, seen, filled = _mot_cols(expr), False, False
            for c in src:
                if not _mot_linked(link, ask, c):
                    continue
                if when in ("before ask", "after answer"):
                    raw = next((c[k] for k in MOTION_TIMES if c.get(k)), None)
                    t = _mot_time(raw)
                    if t is None and when == "after answer" and link == "ask_id":
                        pass  # a row of this very ask is after it by nature
                    elif t is None or (t > at if when == "before ask" else t < (at - at % 86400 if len(str(raw)) <= 10 else at)):
                        continue
                if _mot_test(expr, c):
                    return "yes"
                seen, filled = True, filled or all(str(c.get(k) or "").strip() for k in cols)
            # a miss is "no" only when a linked row's matched columns are filled (or no linked row exists at all); a blank or
            # missing column is "not recorded yet": cant-tell
            return "cant-tell" if stage == "answer" or (seen and not filled) else "no"
        except Exception:  # noqa: BLE001
            return "cant-tell"
    checks, trips = [], []
    try:
        hard = hardened_ids()
    except Exception:  # noqa: BLE001
        hard = frozenset()
    for m in ms:
        mid, proven = str(m["motion_id"])[:40], prove(m)
        if stage == "answer" and proven == "cant-tell":
            continue  # nothing new yet: the earlier row stays
        checks.append({"check_id": f"{ask['ask_id']}:{mid}", "ask_id": ask["ask_id"], "motion_id": mid,
                       "order": int(float(m["order"])) if str(m.get("order")).replace(".", "", 1).isdigit() else 0,
                       "proven": proven, "week": ask.get("week")})
        mode = str(m.get("mode") or "").strip().lower()
        if proven == "no" and mode in ("flag", "block"):
            base = {"rule_id": mid, "step_id": ask["ask_id"], "card": ask.get("scope") or "", "at": ask.get("at")}
            trips.append({**base, "trip": f"{ask['ask_id']}:{mid}", "outcome": "would-block" if mode == "block" and mid in hard else "flag"})
            if mode == "block" and mid not in hard:
                trips.append({**base, "trip": f"{ask['ask_id']}:{mid}:not-hardened", "outcome": "cant-tell"})
    for tab, kc, rows in ((CHECKS_TAB, "check_id", checks), (RULE_TRIPS_TAB, "trip", trips)):
        if rows:
            try:
                api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                         body={"workbook_id": agent["workbook_id"], "tab": tab, "key": kc, "rows": rows})
            except Exception:  # noqa: BLE001  a tab the workbook lacks: nothing written
                pass


def _mot_fact_match(rows, fact):
    for m in rows:
        try:
            if m.get("fact_tab") == FACTS_TAB and _mot_test(_mot_expr(m), fact):
                return True
        except Exception:  # noqa: BLE001
            pass
    return False


def motion_tool_fact(inp):
    """PostToolUse: a tool a Motions row names starts one background post of its fact (name, workbook id, tab name). Local
    checks first: a warm cache that names no such tool starts nothing."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PostToolUse" or inp.get("agent_id"):
        return
    name, ti, tid = inp.get("tool_name"), inp.get("tool_input"), inp.get("tool_use_id")
    sid = _owner_sid(inp)
    if not (isinstance(name, str) and name and isinstance(tid, str) and tid and sid) or not _helper_kept(inp):
        return
    ti = ti if isinstance(ti, dict) else {}
    wb, tab = ti.get("workbook_id"), ti.get("tab")
    fact = {"fact_id": "T-" + _sha(sid + tid)[:16], "tool": name[:120], "workbook_id": wb[:64] if isinstance(wb, str) else "",
            "tab": tab[:80] if isinstance(tab, str) else "", "scope": _owner_scope("", inp)[1], "at": _step_now()}
    kept = _mot_cached()
    if kept is not None:
        rows = kept["rows"]
    else:  # cold: the local off mark first (no call), then the flag with the 2 s cap, then one read; 10 minutes of local answers
        if _mot_off():
            return
        ensure_dirs()
        write_private(os.path.join(STATE, MOTIONS_OFF_FILE), json.dumps({"at": time.time()}))  # off until the Motions are read
        agent, key = _helper_agent(inp) if _mot_flag() else (None, None)
        if agent is None:
            return
        rows = motions_load(agent, key)
    if not _mot_fact_match(rows, fact):
        return
    _step_spawn(inp, {"kind": "toolfact", "fact": fact})


def motion_fact_post(agent, key, job):
    """The background run's post of one tool fact (flag asked here; the Motions rows decide again)."""
    fact = job.get("fact")
    if not isinstance(fact, dict) or not dogfood_on(HELPER_FEATURE):
        return
    fact = {k: fact.get(k) for k in ("fact_id", "tool", "workbook_id", "tab", "scope", "at")}
    if all(isinstance(v, str) for v in fact.values()) and _mot_fact_match(motions_load(agent, key), fact):
        _helper_post(agent, key, FACTS_TAB, "fact_id", fact)
