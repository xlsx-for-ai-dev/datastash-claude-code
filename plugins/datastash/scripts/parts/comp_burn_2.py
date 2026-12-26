# XLI-1082 (XLI-909 S2a): hourly per-agent burn rows from this box's Claude Code transcripts; nothing calls it yet (S3
# wires it behind dogfood_on, R16). Its own reader, not tpc_read (R14). Prices as ops/tools/agent-burn.py (S4 retires it).
BURN_PRICES = (("opus-5-5", 4.0, 20.0, 0.20), ("opus", 5.0, 25.0, 0.50), ("sonnet-5-5", 2.0, 10.0, 0.10),
               ("sonnet-5", 2.0, 10.0, 0.20), ("sonnet", 3.0, 15.0, 0.30), ("haiku-5", 0.10, 0.50, 0.01),
               ("haiku", 1.0, 5.0, 0.10))  # (model id part, USD per million input, output, cache read), first match wins
BURN_SUMS = (("input_tokens", "input_tokens"), ("cache_read_tokens", "cache_read_input_tokens"),
             ("cache_write_tokens", "cache_creation_input_tokens"), ("output_tokens", "output_tokens"))
BURN_TAB = "Agent burn: {name}"


def _burn_usd(model, u, fast):
    """One message's API-equivalent USD: cache write 1.25 x input (5 min) or 2 x (1 h), fast 2 x; 0 for an unknown model."""
    p = next(((i, o, r) for s, i, o, r in BURN_PRICES if s in model), None)
    if not p:
        return 0.0
    cc = u.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens") or 0
    w5m = cc.get("ephemeral_5m_input_tokens")
    w5m = max((u.get("cache_creation_input_tokens") or 0) - w1h, 0) if w5m is None else w5m
    usd = (u.get("input_tokens", 0) * p[0] + u.get("output_tokens", 0) * p[1] + u.get("cache_read_input_tokens", 0) * p[2]
           + w5m * p[0] * 1.25 + w1h * p[0] * 2.0) / 1e6
    return usd * (2.0 if fast else 1.0)


def _burn_lines(path, fails):
    """The lines of path; an error opening or reading it (OSError) ends them and appends path to fails (a list)."""
    fh = None
    try:
        fh = open(path, errors="replace")
        yield from fh
    except OSError:
        if isinstance(fails, list):
            fails.append(path)
    finally:
        if fh is not None:
            fh.close()


def burn_hour_rows(paths, agent, now, fails=None):
    """One row per (whole UTC hour, model family) of the 48 h before now's hour, the running hour left out, summed over
    paths (main transcripts first: a message id counts once, from the first file that has it; streaming repeats keep the
    largest value per usage field). woken is None (S2b). Never raises or prints. XLI-1083 (R25): each file that cannot be
    opened or read to its end (OSError, or a line nested past the recursion limit) is appended to fails when fails is a
    list (one counted read failure); the other files still count."""
    from datetime import timedelta
    try:
        end = _burn_hour(now)
        start, msgs = end - timedelta(hours=BURN_HISTORY_HOURS), {}
        for path in paths if isinstance(paths, (list, tuple)) else ():
            for line in _burn_lines(path, fails) if isinstance(path, str) else ():
                try:
                    d = json.loads(line)
                    m, h = d.get("message") or {}, _burn_hour(d.get("timestamp"))
                    u, model, mid = m.get("usage"), m.get("model"), m.get("id") or d.get("requestId")
                    tools = [c["id"] for c in m.get("content") or () if isinstance(c, dict)
                             and c.get("type") == "tool_use" and isinstance(c.get("id"), str)]
                except RecursionError:
                    if isinstance(fails, list):
                        fails.append(path)
                    break
                except (ValueError, AttributeError, TypeError):
                    continue
                if d.get("type") != "assistant" or not isinstance(u, dict) or not isinstance(model, str) or not model \
                        or model.startswith("<") or not isinstance(mid, str) or not mid or h is None:
                    continue
                rec = msgs.setdefault(mid, {"path": path, "model": model, "h": h, "u": {}, "cc": {}, "tools": set()})
                if rec["path"] != path:
                    continue
                rec["h"] = min(rec["h"], h)
                for got, src in ((rec["u"], u), (rec["cc"], u.get("cache_creation"))):
                    for k, v in (src.items() if isinstance(src, dict) else ()):
                        if isinstance(v, int) and not isinstance(v, bool) and v > got.get(k, 0):
                            got[k] = v
                rec["fast"] = rec.get("fast") or u.get("speed") == "fast"
                rec["tools"].update(tools)
        rows = {}
        for rec in msgs.values():
            if not start <= rec["h"] < end:
                continue
            fam = next((f for f in ("opus", "sonnet", "haiku") if f in rec["model"]), rec["model"])
            hour = rec["h"].strftime("%Y-%m-%dT%H:00:00Z")
            r = rows.setdefault(hour + "|" + fam, {"key": f"{hour}|{agent}|{fam}", "hour": hour, "agent": agent,
                                                   "model": fam, **{k: 0 for k, _ in BURN_SUMS}, "est_usd": 0.0,
                                                   "tool_calls": 0, "woken": None})
            u = dict(rec["u"], cache_creation=rec["cc"])
            for k, src in BURN_SUMS:
                r[k] += u.get(src, 0)
            r["est_usd"] += _burn_usd(rec["model"], u, rec.get("fast"))
            r["tool_calls"] += len(rec["tools"])
        for r in rows.values():
            r["est_usd"] = round(r["est_usd"], 4)
        return sorted(rows.values(), key=lambda r: r["key"])
    except Exception:
        return []


def burn_files(folder, now):
    """The transcripts of <CLAUDE_DIR>/projects/<folder> touched since the 48 h window began, each session's main file
    then its subagents' (tpc_files: this user's regular files there only). [] for a bad, missing or empty folder."""
    try:
        if not isinstance(folder, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,255}", folder):
            return []
        d, cut, out = os.path.join(_tpc_projects_root(), folder), _burn_hour(now).timestamp() - BURN_HISTORY_HOURS * 3600, []
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n)
            try:
                if n.endswith(".jsonl") and os.lstat(p).st_mtime >= cut:
                    out += [f for f, _card, _review in tpc_files(p, n[:-len(".jsonl")])]
            except OSError:
                continue
        return out
    except Exception:
        return []


def burn_send(agent, key, rows, now):
    """Make "Agent burn: <name>" in the agent's own workbook if it is missing (R21; a 409 means it is there), upsert rows
    by "key" (R15, R20), then one where-delete of the hours before the 48 h window. Never raises, never prints (R22):
    "written" when every call went through, "bad_agent" when agent is not a dict or has no workbook_id (no call made),
    "no_rows" when rows is empty (no call made), "refused" when any call was refused (an error flag or a raised error);
    the rest is then not tried."""
    from datetime import timedelta
    if not isinstance(agent, dict) or not agent.get("workbook_id"):
        return "bad_agent"
    if not rows:  # XLI-1391: no rows, no tab: the tab is made with the first row
        return "no_rows"
    try:
        wb, tab = agent["workbook_id"], BURN_TAB.format(name=_clean(agent.get("name"), 64))
        cut = (_burn_hour(now) - timedelta(hours=BURN_HISTORY_HOURS)).strftime("%Y-%m-%dT%H:00:00Z")
        try:
            api_json("POST", "/api/v1/agent/tabs", key, body={"workbook_id": wb, "name": tab, "key_column": "key",
                                                              "columns": [{"name": "key", "type": "text"}]}, timeout=30)
        except ApiError as e:
            if e.status != 409:
                return "refused"
        for tool, args in (("ledger_rows_upsert", {"rows": list(rows), "key": "key"}),
                           ("ledger_rows_delete", {"where": {"lt": ["hour", cut]}})):
            is_err, _body = mcp_tool(key, tool, {"workbook_id": wb, "tab": tab, **args}, timeout=60)
            if is_err:
                return "refused"
        return "written"
    except Exception:
        return "refused"


def burn_woken(s, rows, now):
    """XLI-1086 (S2b): new rows (the input is never changed, R30) with "woken" set per whole UTC hour H = [h, h+1h) from
    agent s's own finished waits (waits-<s>.rows) and jobs (jobs-<s>.json) only; the open waits-<s>.json is not read, so
    an idle stretch counts once it closes (R27). True: a notice or subagent span overlaps H, an idle wait ends in H (the
    person typed), or a job started before h+1h and has no ended or ended after h. False only when one idle wait runs
    from h or before to h+1h or later and nothing is True. Else None (R4), and None for the running hour on (R17).
    An "ask" wait is ignored (R32). A jobs file that exists but is not good (R33) makes no hour False; an absent one is no jobs.
    These records cover only this agent's own session, while burn_hour_rows sums every session in the folder (R28), so
    burn in an hour marked False may come from another session. Never raises or prints (R22): a bad slug, file or row
    reads as nothing; a non-dict row is passed through unchanged."""
    try:
        rows = list(rows) if isinstance(rows, (list, tuple)) else []
        out = [dict(r, woken=None) if isinstance(r, dict) else r for r in rows]
        end = _burn_hour(now)
        if not isinstance(s, str) or not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", s) or end is None:
            return out
        spans, idle = [], []
        for w in waits_rows(s)[0]:
            a, b = w.get("start"), w.get("end")
            if w.get("label") in ("notice", "subagent"):
                spans.append((a, b))
            elif w.get("label") == "idle":
                idle.append((a, b))
        jd = read_json(_jobs_path(s), None)
        bad = jd is None and os.path.exists(_jobs_path(s))
        jobs = jd.get("jobs") if jd is not None else {}
        bad = bad or not isinstance(jobs, dict)
        for j in jobs.values() if isinstance(jobs, dict) else ():
            a, b = (j.get("started"), j.get("ended")) if isinstance(j, dict) else (None, None)
            if _waits_num(a) and (b is None or _waits_num(b)):
                spans.append((a, float("inf") if b is None else b))
            else:
                bad = True
        for r in out:
            hd = _burn_hour(r.get("hour")) if isinstance(r, dict) else None
            if hd is None or hd >= end:
                continue
            h = hd.timestamp()
            h1 = h + 3600
            if any(a < h1 and b > h for a, b in spans) or any(h <= b < h1 for _a, b in idle):
                r["woken"] = True
            elif not bad and any(a <= h and b >= h1 for a, b in idle):
                r["woken"] = False
        return out
    except Exception:
        return [dict(r, woken=None) if isinstance(r, dict) else r for r in rows] if isinstance(rows, list) else []


# XLI-1083 (XLI-909 S3): the hourly wiring in the hook listener, behind dogfood_on("burn-notices") (R6, R16).
BURN_SENT = "burn-sent-{s}.json"  # in STATE, mode 600: {"ran": last judged hour handled, "sent": [[agent, rule, hour]]}
BURN_FIRST, BURN_EVERY = 30, 600  # the thread's first look after a listener starts, then about every 10 min


def _burn_alert(agent, key, s, n, to):
    """One inbox alert for notice n (numbers only, R28's default words for idle); True when it went (R5)."""
    usd, base, hour, rule = n.get("usd") or 0.0, n.get("baseline"), n["hour"], n["rule"]
    text = f"{rule}: {usd:.2f} USD in the hour from {hour}" + (f" (usual hour {base:.2f} USD)" if base else "") \
        + ("; burn the agent's records cannot explain" if rule == "idle" else "")
    try:
        api_json("POST", INBOX_PATH, key, body={
            "workbook_id": agent["workbook_id"], "to": to, "subject": f"Burn alert ({rule}): {usd:.2f} USD, {hour}",
            "message": text, "kind": "alert",
            "idempotency_key": f"burn|{s}|{rule}|{hour}" + ("|person" if to == "person" else "")}, timeout=30)
        return True
    except Exception:  # noqa: BLE001  a refused or unanswered send: no sent entry, tried again that hour
        return False


def burn_hourly(agent, key, folder, now, sid=None):
    """Once per whole hour per agent (R40, a "ran" marker): gate dogfood_on("burn-notices") (R16), read the folder's
    transcripts, write "Agent burn: <name>" (burn_send) and send each notice burn_notices finds as an inbox alert to the
    agent's own name, an idle one also to the person (R5). Any read failure: status read_failed, no write, no notice
    (R25, R37). The sent list keeps each notice's judged hour (R9), 48 h. Never raises or prints (R22)."""
    from datetime import timedelta
    res = {"status": "off", "read_failures": 0, "rows": 0, "write": None, "notices": 0, "sent": 0}
    try:
        s = agent.get("slug") if isinstance(agent, dict) else None
        if not isinstance(s, str) or not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", s) or _burn_hour(now) is None:
            return res
        path, judged = os.path.join(STATE, BURN_SENT.format(s=s)), _burn_hour(now) - timedelta(hours=1)
        d = read_json(path, {})
        ran = d.get("ran") if isinstance(d.get("ran"), str) else None
        sent = [list(e) for e in (d.get("sent") if isinstance(d.get("sent"), list) else ())
                if isinstance(e, list) and len(e) == 3 and all(isinstance(x, str) for x in e)
                and _burn_hour(e[2]) is not None and _burn_hour(e[2]) >= judged - timedelta(hours=BURN_HISTORY_HOURS)]
        if ran == judged.strftime("%Y-%m-%dT%H:00:00Z"):
            res["status"] = "skipped"  # R47: this hour was handled: no read, no call, never a "done" of zeros
            return res
        went = True
        if dogfood_on("burn-notices"):
            ident = None  # R50: the computer folder path alerts folder_identity's agent id and tab label, never the basename
            if "computer" in agent:
                try:
                    ident = folder_identity(dict(agent, sid=sid))  # R55: a copy with the session id; the shared record stays clean
                except Exception:  # noqa: BLE001
                    ident = None
            fails = []
            rows = burn_hour_rows(burn_files(folder, now), ident[1] if ident else agent.get("name"), now, fails)  # R56
            res.update(read_failures=len(fails), rows=len(rows))
            if fails:
                res["status"] = "read_failed"
                log(s, f"burn: read_failed files={len(fails)}")
                return res
            rows = burn_woken(s, rows, now)
            agent = dict(agent, name=ident[1]) if ident else agent
            if "computer" in agent and not ident:  # R50/R52: no identity: nothing written or sent, the hour is tried again
                res["write"] = None
            else:
                res["write"] = burn_send(agent, key, rows, now)
            held = "computer" in agent and not ident or res["write"] == "bad_agent"  # R51: bad_agent = no workbook yet
            todo = burn_notices(rows, now, sent)
            if held:
                res["status"], res["alerts_skipped"], went = ("no_identity" if "computer" in agent and not ident else "no_workbook"), len(todo), False
            for n in () if held else todo:
                to = ident[0] if ident else n["agent"]
                ok = all([_burn_alert(agent, key, s, n, t) for t in [to] + (["person"] * (n["rule"] == "idle"))])
                res["notices"] += 1
                if ok:
                    sent.append([n["agent"], n["rule"], n["hour"]])
                    res["sent"] += 1
                went = went and ok
            res["status"] = res["status"] if held else "done"
        ensure_dirs()
        write_private(path, json.dumps({"ran": judged.strftime("%Y-%m-%dT%H:00:00Z") if went else ran, "sent": sent}))
        log(s, f"burn: {res['status']} rows={res['rows']} write={res['write']} notices={res['notices']} sent={res['sent']} held={res.get('alerts_skipped', 0)}")
        return res
    except Exception:  # noqa: BLE001
        return res


def burn_thread(agent, folder, live, stop, sid=None):
    """The hook listener's hourly look: about BURN_FIRST s after it starts, then about every BURN_EVERY s, with the
    listener's live key (no new key read); burn_hourly itself runs once per whole hour."""
    from datetime import datetime, timezone
    wait = BURN_FIRST
    while not stop.wait(wait * random.uniform(0.9, 1.1)):
        wait = BURN_EVERY
        if live.get("key"):
            try:  # XLI-1358: kept step results are sent again about every 10 min, quietly
                _stepcmd_replay(agent, live["key"], False, say=lambda *a: None)
            except Exception:  # noqa: BLE001
                pass
            burn_hourly(agent, live["key"], folder, datetime.now(timezone.utc), sid)


_BURN_STARTED = []  # R44: the one hourly thread of this process (a second start while it runs makes none)
_BURN_LOCK = threading.Lock()


def start_burn_hourly(agent, project, live, stop, printer=None, sid=None):
    """R44: the ONE shared start, called from both listener entry points (computer_listen, _listen_loop). Only a hook
    listener (printer None) for a plain agent (not the person, not a via agent) with a folder starts it; one process
    never runs two hourly threads. Returns stop when a thread started, else None. Never raises."""
    try:
        folder = _cc_project_folder(project)
        if printer is not None or not folder or is_person(agent) or agent.get("via"):
            return None
        with _BURN_LOCK:
            if any(t.is_alive() for t in _BURN_STARTED):
                return None
            t = threading.Thread(target=burn_thread, args=(agent, folder, live, stop, sid), daemon=True, name="datastash-burn")
            t.start()
            _BURN_STARTED[:] = [t]
    except Exception:  # noqa: BLE001
        return None
    return stop
