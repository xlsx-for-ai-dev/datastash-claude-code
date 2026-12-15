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


def burn_hour_rows(paths, agent, now):
    """One row per (whole UTC hour, model family) of the 48 h before now's hour, the running hour left out, summed over
    paths (main transcripts first: a message id counts once, from the first file that has it; streaming repeats keep the
    largest value per usage field). woken is None (S2b). Never raises or prints."""
    from datetime import timedelta
    try:
        end = _burn_hour(now)
        start, msgs = end - timedelta(hours=BURN_HISTORY_HOURS), {}
        for path in paths if isinstance(paths, (list, tuple)) else ():
            try:
                fh = open(path, errors="replace") if isinstance(path, str) else None
            except OSError:
                fh = None
            for line in fh or ():
                try:
                    d = json.loads(line)
                    m, h = d.get("message") or {}, _burn_hour(d.get("timestamp"))
                    u, model, mid = m.get("usage"), m.get("model"), m.get("id") or d.get("requestId")
                    tools = [c["id"] for c in m.get("content") or () if isinstance(c, dict)
                             and c.get("type") == "tool_use" and isinstance(c.get("id"), str)]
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
            if fh:
                fh.close()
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
    "refused" when any call was refused (an error flag or a raised error); the rest is then not tried."""
    from datetime import timedelta
    if not isinstance(agent, dict) or not agent.get("workbook_id"):
        return "bad_agent"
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
