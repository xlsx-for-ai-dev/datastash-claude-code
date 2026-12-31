# XLI-1432 (part A of XLI-1430): `dds savings` / `datastash savings`, the free savings report. A trimmed study-ship reader
# reads this computer's own Claude Code transcripts of the last full local ISO week (Monday 00:00 to Sunday 24:00, one
# `week` value, never a rolling 7 days), collapses them by (week, event, tool, program, model) into total rows of only
# allow-listed keys and values, sends them in one POST /api/v1/savings/study (no sign-in) and shows the report as given. No raw line,
# path, URL, host, user name or text leaves this computer; the server checks the same allow-list again.
SAVINGS_PATH = "/api/v1/savings/study"  # XLI-1457 X1: public, no sign-in, nothing kept
SAVINGS_EVENTS = ("msg", "tool", "prompt", "hook", "dds", "unknown")
SAVINGS_BUILTIN_TOOLS = frozenset("Bash Read Edit Write Grep Glob Agent Task WebFetch WebSearch NotebookEdit TodoWrite "
                                  "SendMessage Skill ToolSearch".split())
SAVINGS_PROGRAMS = frozenset("git gh npm node python3 bash datastash dds docker pip cargo claude linear-card card-step "
                             "systemctl crontab apt".split())
# datastash's own tool names (sent by name); any other ledger_* name is sent as other, any other MCP tool as mcp
SAVINGS_DDS_TOOLS = frozenset("""ledger_account_delete ledger_account_key ledger_agent_handoff ledger_agent_heartbeat
ledger_agent_job ledger_agent_key ledger_agent_list ledger_agent_reach ledger_agent_register ledger_agent_repo
ledger_agent_result ledger_agent_status ledger_agent_switch_off ledger_agent_undo ledger_agent_workbook ledger_agents_list
ledger_agents_note ledger_changes ledger_column_delete ledger_column_set ledger_cursor_key ledger_export ledger_feedback
ledger_feedback_send ledger_feeds_setup ledger_help ledger_import ledger_inbox_mark ledger_inbox_read ledger_inbox_send
ledger_inbox_sent ledger_inbox_webhook ledger_job_status ledger_person_delete ledger_person_watch ledger_repeats
ledger_report ledger_row_handled ledger_rows_aggregate ledger_rows_delete ledger_rows_filter ledger_rows_get
ledger_rows_since ledger_rows_upsert ledger_rule ledger_savings ledger_services ledger_share_copy ledger_share_create
ledger_share_revoke ledger_space ledger_tab_add ledger_tab_delete ledger_tab_hook ledger_tab_make_from ledger_tab_rename
ledger_timer_cancel ledger_timer_list ledger_timer_set ledger_upload_link ledger_watch_list ledger_watch_remove
ledger_watch_set ledger_workbook_archive ledger_workbook_create ledger_workbook_delete ledger_workbook_import
ledger_workbook_list ledger_workbook_open ledger_workbook_rename ledger_workbook_unarchive""".split())
SAVINGS_DDS_PREFIXES = ("mcp__plugin_datastash_datastash__", "mcp__claude_ai_datastash__", "mcp__datastash__")
SAVINGS_MODEL_RE = re.compile(r"claude-[a-z0-9-]{1,40}")
# study-ship's SECRET regex
SAVINGS_SECRET = re.compile(r"(sk-[\w-]{8,}|gh[pousr]_\w{16,}|github_pat_\w+|lin_api_\w+|AKIA[0-9A-Z]{16}|xox[a-z]-[\w-]+"
                            r"|eyJ[\w-]{10,}\.[\w.-]+|(?<![\w+=-])(?=[\w+=-]*\d)(?=[\w+=-]*[A-Za-z])[A-Za-z0-9_+=]{32,}(?![\w+=-]))")
SAVINGS_USAGE = ("Usage: dds savings [--show|--yes]\n  Your free savings report, no account needed: reads last week's Claude "
                 "Code helper runs on this computer and shows the counts it would send. dds savings asks y/N before it sends "
                 "(nothing is kept); --show only prints them; --yes sends without asking.\n"
                 "       dds savings --logs DIR [--show|--yes]\n  The same from an agent's own logs folder, last week: with "
                 "no flag it only previews the totals; --show prints them; --yes sends them.")
SAVINGS_SENT_LINE = ("Read on this computer from last week's helper runs; only counts and fixed labels were sent, "
                     "and nothing was kept.")
SAVINGS_NO_RUNS = "No helper runs found last week. Run it again after your helpers have worked."
SAVINGS_UPDATING = "The savings report is being updated. Try again later."
SAVINGS_KIND_WORDS = {"orient": "plan and research", "check state": "status check", "coordinate": "hand-off"}
SAVINGS_PROMPT = "Send these counts to datastash? Nothing is kept. y/N"
SAVINGS_NOT_ON = "The savings report is not on yet."
SAVINGS_TOO_MANY = "Too many reports from this network just now. Try again later."


def savings_last_week(now):
    """(monday "YYYY-MM-DD", start epoch, end epoch) of the last full local ISO week before `now`."""
    import datetime
    d = datetime.datetime.fromtimestamp(now).date()
    this_monday = d - datetime.timedelta(days=d.weekday())
    last = this_monday - datetime.timedelta(days=7)
    at = lambda x: time.mktime((x.year, x.month, x.day, 0, 0, 0, 0, 0, -1))  # noqa: E731
    return last.strftime("%Y-%m-%d"), at(last), at(this_monday)


def _savings_epoch(ts):
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _savings_tool(name):
    name = name if isinstance(name, str) else ""
    if name in SAVINGS_BUILTIN_TOOLS:
        return name
    for p in SAVINGS_DDS_PREFIXES:
        if name.startswith(p):
            name = name[len(p):]
            return name if name in SAVINGS_DDS_TOOLS else "other"
    if name.startswith("mcp__"):
        return "mcp"
    return name if name in SAVINGS_DDS_TOOLS else "other"


def _savings_program(target):
    words = target.split() if isinstance(target, str) else []
    return words[0] if words and words[0] in SAVINGS_PROGRAMS else "other"


def _savings_model(m):
    ok = isinstance(m, str) and SAVINGS_MODEL_RE.fullmatch(m) and not SAVINGS_SECRET.search(m)
    return m if ok else "other"


def savings_runs(runs, window=None):
    """{"v": 2, "totals": [row, ...]}: whole helper runs (each {t0, t1 epoch seconds, calls [(tool, program, model, minutes,
    errors, retries)], tin, tout, blocked}) that start in `window` (start, end; default the last full local week). One row per
    (week, tool, program, model): the run's kind is the (tool, program) pair with the most minutes (a tie takes the first
    seen), the model its most used claude-* id; `runs` counts the runs, the rest are sums. A run with no tool call is skipped."""
    import datetime
    start, end = window or savings_last_week(time.time())[1:]
    rows = {}
    for run in runs:
        calls = run.get("calls") or []
        if not calls or run.get("t0") is None or not start <= run["t0"] < end:
            continue
        mins, models = {}, {}
        for tool, program, model, minutes, _e, _r in calls:
            mins[(tool, program)] = mins.get((tool, program), 0.0) + minutes
            models[model] = models.get(model, 0) + 1
        pair = max(mins, key=lambda k: round(mins[k], 3))  # max() keeps the first of equal values
        model = max(models, key=lambda k: models[k])
        d = datetime.date.fromtimestamp(run["t0"])
        week = (d - datetime.timedelta(days=d.weekday())).strftime("%Y-%m-%d")
        key = (week, "tool", pair[0], pair[1], model)
        r = rows.setdefault(key, dict(zip(("week", "event", "tool", "program", "model"), key), count=0, errors=0, retries=0,
                                      hook_blocks=0, tokens_in=0, tokens_out=0, minutes=0.0, runs=0))
        r["count"] += len(calls)
        r["errors"] += sum(c[4] for c in calls)
        r["retries"] += sum(c[5] for c in calls)
        r["hook_blocks"] += run.get("blocked", 0)
        r["tokens_in"] += run.get("tin", 0)
        r["tokens_out"] += run.get("tout", 0)
        r["minutes"] += max(0.0, (run["t1"] - run["t0"]) / 60)
        r["runs"] += 1
    for r in rows.values():
        r["minutes"] = round(r["minutes"], 4)
    return {"v": 2, "totals": list(rows.values())}


def _savings_run_rows(lines, now):
    """Whole-run rows from the lines that carry a `run` id (a subagent transcript's own id, kept in memory only, never sent)."""
    runs = {}
    for x in lines:
        rid = x.get("run")
        t0, t1 = _savings_epoch(x.get("t_start")), _savings_epoch(x.get("t_end"))
        if rid is None or t0 is None:
            continue
        r = runs.setdefault(rid, {"t0": t0, "t1": t0, "calls": [], "tin": 0, "tout": 0, "blocked": 0})
        r["t0"], r["t1"] = min(r["t0"], t0), max(r["t1"], t1 if t1 is not None else t0)
        if x.get("event") == "tool":
            tool = _savings_tool(x.get("tool"))
            r["calls"].append((tool, _savings_program(x.get("target")) if tool == "Bash" else None,
                               _savings_model(x.get("model")), max(0.0, (t1 - t0) / 60) if t1 is not None else 0.0,
                               1 if x.get("ok") is False else 0, 1 if x.get("retry_of") else 0))
        elif x.get("event") == "msg":
            for k, v in (("tin", x.get("tokens_in")), ("tout", x.get("tokens_out"))):
                r[k] += v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0
        elif x.get("event") == "hook":
            r["blocked"] += 1 if x.get("blocked") is True else 0
    return savings_runs(list(runs.values()), savings_last_week(now)[1:])["totals"]


def savings_body(lines, now):
    """{"v": 2, "totals": [row, ...]} from study-ship-shaped lines of the last full week. Lines with a `run` id become whole-run
    rows (with `runs`); a line with none is collapsed per (week, event, tool, program, model) as before and carries no `runs`
    (cmd_savings hands in run lines only, so the main session is never sent)."""
    week, start, end = savings_last_week(now)
    rows = {}
    for x in lines:
        t0, t1 = _savings_epoch(x.get("t_start")), _savings_epoch(x.get("t_end"))
        if x.get("run") is not None or t0 is None or not start <= t0 < end:
            continue
        event = x.get("event") if x.get("event") in SAVINGS_EVENTS else "unknown"
        tool = _savings_tool(x.get("tool")) if event in ("tool", "dds") else None
        program = _savings_program(x.get("target")) if tool == "Bash" else None
        key = (week, event, tool, program, _savings_model(x.get("model")))
        r = rows.setdefault(key, dict(zip(("week", "event", "tool", "program", "model"), key), count=0, errors=0, retries=0,
                                      hook_blocks=0, tokens_in=0, tokens_out=0, minutes=0.0))
        r["count"] += 1
        r["errors"] += 1 if x.get("ok") is False else 0
        r["retries"] += 1 if x.get("retry_of") else 0
        r["hook_blocks"] += 1 if x.get("blocked") is True else 0
        for k in ("tokens_in", "tokens_out"):
            v = x.get(k)
            r[k] += v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0
        r["minutes"] += max(0.0, (t1 - t0) / 60) if t1 is not None else 0.0
    for r in rows.values():
        r["minutes"] = round(r["minutes"], 4)
    return {"v": 2, "totals": list(rows.values()) + _savings_run_rows(lines, now)}


def _savings_command(cmd):
    """The first real program of a shell command (study-ship's shell(), trimmed): never an argument."""
    for seg in re.split(r"\n|;|&&|\|\|?", str(cmd or "")):
        w = seg.split()
        while w and (re.match(r"^\w+=", w[0]) or w[0] in ("sudo", "timeout", "nice", "env", "nohup", "(", "{")
                     or re.fullmatch(r"\d+[smh]?", w[0])):
            w = w[1:]
        if not w or w[0] in ("cd", "set", "export", "source") or w[0].startswith("#"):
            continue
        return os.path.basename(w[0])
    return None


def _savings_file(path, out):
    """One transcript's lines, study-ship-shaped but only the fields savings_body reads."""
    prev, msgs, pend, failed = None, {}, {}, set()
    try:
        f = open(path, "rb")
    except OSError:
        return
    with f:
        for raw in f:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            kind, ts = d.get("type"), d.get("timestamp")
            if kind not in ("assistant", "user", "attachment") or not isinstance(ts, str):
                continue
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            if kind == "assistant":
                mid, u = msg.get("id"), msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                if mid:
                    m = msgs.setdefault(mid, {"event": "msg", "t_start": prev or ts, "model": msg.get("model")})
                    m.update(t_end=ts, tokens_in=u.get("input_tokens"), tokens_out=u.get("output_tokens"))
                for c in msg.get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("id"):
                        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
                        sig = (c.get("name"), hashlib.sha256(json.dumps(inp, sort_keys=True).encode()).hexdigest())
                        pend[c["id"]] = {"event": "tool", "tool": c.get("name"), "t_start": ts, "model": msg.get("model"),
                                         "target": _savings_command(inp.get("command")) if c.get("name") == "Bash" else None,
                                         "retry_of": sig in failed, "sig": sig}
            elif kind == "user":
                content = msg.get("content")
                results = [r for r in content if isinstance(r, dict) and r.get("type") == "tool_result"] \
                    if isinstance(content, list) else []
                for r in results:
                    line = pend.pop(r.get("tool_use_id"), None)
                    if line is None:
                        continue
                    bad = bool(r.get("is_error"))
                    if bad:
                        failed.add(line["sig"])
                    line.update(t_end=ts, ok=not bad)
                    out.append(line)
                    if re.search(r"ledger_inbox_(send|read)$", str(line.get("tool") or "")):
                        out.append(dict(line, event="dds"))
                if not results:
                    out.append({"event": "prompt", "t_start": ts, "t_end": ts})
            else:
                a = d.get("attachment") if isinstance(d.get("attachment"), dict) else {}
                t = str(a.get("type") or "")
                if t.startswith("hook_"):
                    ms = a.get("durationMs") if isinstance(a.get("durationMs"), (int, float)) else 0
                    end = _savings_epoch(ts)
                    t0 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(end - ms / 1000)) if end else ts
                    out.append({"event": "hook", "t_start": t0, "t_end": ts,
                                "blocked": t == "hook_blocking_error"})
            prev = ts
    out.extend(msgs.values())


def savings_lines(start):
    """Every line of this computer's Claude Code transcripts changed since `start` (the caller keeps the week)."""
    out = []
    for root, _dirs, files in os.walk(os.path.join(CLAUDE_DIR, "projects")):
        for n in files:
            p = os.path.join(root, n)
            try:
                if n.endswith(".jsonl") and os.path.getmtime(p) >= start:
                    mark = len(out)
                    _savings_file(p, out)
                    if os.sep + "subagents" + os.sep in p:  # one subagent file is one run; the id stays in memory
                        for x in out[mark:]:
                            x["run"] = p
            except OSError:
                continue
    return out


def _savings_num(x):
    return f"{x:g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _savings_show(r, head=None):
    """The report as given, as plain lines (benefits: runs and the time given back)."""
    if r.get("savings") == "off" or "top3" not in r:
        return [str(r.get("message") or r.get("error") or "No savings report came back.")]
    lines = [f"Your {r.get('title', 'savings report')} " + (head or f"(last week). {SAVINGS_SENT_LINE}")]
    kinds = [f"{_savings_num(t.get('runs_per_week'))} {SAVINGS_KIND_WORDS.get(t.get('kind'), t.get('kind'))}"
             for t in r.get("top3") or [] if isinstance(t, dict)]
    lines.append(f"Last week your helpers did {_savings_num(r.get('runs_per_week'))} runs" + (": " + ", ".join(kinds) if kinds else "") + ".")
    for k, who, measured in (("dds_hours", "datastash", " on runs like these"), ("pt_hours", "process tracking", "")):
        v = r.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            lines.append(f"Time {who} gives back{measured}: about {_savings_num(v)} hours a week.")
        else:
            lines.append(f"Time {who} gives back: not measured yet. We only quote runs we have measured on our own helpers.")
    for k in ("compare_line", "next_step"):
        if r.get(k):
            lines.append(str(r[k]))
    return lines


def cmd_savings(args):
    """`dds savings [--show|--yes]`, `dds savings --logs DIR [--show|--yes]`: no account; show, ask y/N, send once."""
    logs, flags = None, list(args)
    if flags[:1] == ["--logs"] and len(flags) >= 2:
        logs, flags = flags[1], flags[2:]
    if len(flags) > 1 or set(flags) - {"--show", "--yes"}:
        print(SAVINGS_USAGE)
        return 0 if args[:1] in (["-h"], ["--help"], ["help"]) else 1
    mode = flags[0] if flags else ""
    head = None
    if logs is not None:
        body, head = savings_study(logs, mode), STUDY_SENT_HEAD
        if not isinstance(body, dict):
            return body
    else:
        now = time.time()
        _week, start, _end = savings_last_week(now)
        body = savings_body([x for x in savings_lines(start) if x.get("run") is not None], now)
    if not body["totals"]:
        print(SAVINGS_NO_RUNS)
        return 0
    if mode != "--yes":
        print(json.dumps(body, indent=1, sort_keys=True))
        if mode == "--show":
            return 0
        print(SAVINGS_PROMPT)
        try:
            ok = sys.stdin.readline().strip().lower() in ("y", "yes")
        except (OSError, ValueError, AttributeError):
            ok = False
        if not ok:
            print("Nothing was sent. To send these counts, run this again with --yes.")
            return 0
    try:  # no sign-in, no key, no folder or session header: the server keeps nothing
        r = api_json("POST", SAVINGS_PATH, None, body=body, timeout=60)
    except ApiError as e:
        print(SAVINGS_NOT_ON if e.status == 404 else SAVINGS_TOO_MANY if e.status == 429
              else SAVINGS_UPDATING if e.status == 400 and e.body.get("field") in ("v", "runs")
              else f"The savings report did not come back (HTTP {e.status}"
              + (f", {e.body.get('error')} {e.body.get('field')}" if e.body.get("error") else "") + ").")
        return 1
    except (OSError, ValueError):
        print("The savings report did not come back: no answer from datastash. Try again shortly.")
        return 1
    print("\n".join(_savings_show(r if isinstance(r, dict) else {}, head)))
    return 0


# --- XLI-1457 Part P: `dds savings --logs DIR [--yes]` (alias `dds time study`) runs EPM's pinned extractor
# (senoff/bin-instruments study-extract.py, vendored byte for byte) on an agent's own logs, numbers only. Its output is
# never shown; its CSV is collapsed into the same total rows as savings_body and deleted; nothing is sent without --yes.
STUDY_EXTRACT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "study_extract.py")
STUDY_EXTRACT_COMMIT = "a87666754c77cfb875fe3dbbe35ea62d545e156f"
STUDY_EXTRACT_HEADER_VERSION = 1
STUDY_NOT_RUN = "The study did not run: the log reader stopped, so nothing was sent."
STUDY_SENT_HEAD = "(from the logs folder). Read on this computer; only counts and fixed labels were sent, and nothing was kept."
STUDY_TOTALS_CAP = 2 * 1024 ** 3  # a disk bound for the extractor's temporary CSV, not a data bound (the days are bounded by --since)
STUDY_TOO_LARGE = "Your history is too large to read last week whole. Nothing was sent."


def study_totals(csv_path, window=None):
    """{"v": 2, "totals": [row, ...]} from the extractor's CSV: rows are grouped by subagent_key (one key is one run, from its
    first to its last ts_ms); rows with no subagent_key are the main session and add nothing. Only runs that start inside
    the window (start epoch, end epoch) count; None on another header version."""
    import csv
    runs, starts = {}, {}
    with open(csv_path, newline="") as f:
        if f.readline().strip() != f"#header-version={STUDY_EXTRACT_HEADER_VERSION}":
            return None
        num = lambda v: int(v) if str(v).isdigit() else 0  # noqa: E731
        for x in csv.DictReader(f):
            ms, sub, kind, block = num(x.get("ts_ms")), x.get("subagent_key"), x.get("record_type"), x.get("block_type")
            if not ms or not sub:
                continue
            r = runs.setdefault((x.get("session_key"), sub), {"t0": ms / 1000, "t1": ms / 1000, "calls": [], "tin": 0, "tout": 0, "blocked": 0, "msgs": {}})
            r["t0"], r["t1"] = min(r["t0"], ms / 1000), max(r["t1"], ms / 1000)
            if kind == "assistant" and block == "tool_use":
                name = x.get("tool_name") or ""
                tool = "mcp" if name.startswith("mcp:") else _savings_tool(name)
                starts[x.get("tool_use_key")] = (ms, r, tool, _savings_program(x.get("bash_cmd")) if tool == "Bash" else None,
                                                 _savings_model(x.get("model")))
            if kind == "assistant" and x.get("message_key"):
                m = r["msgs"].setdefault(x["message_key"], [0, 0])
                m[0], m[1] = max(m[0], num(x.get("input"))), max(m[1], num(x.get("output")))
            elif kind == "user" and block == "tool_result":
                t = starts.pop(x.get("tool_use_key"), None)
                if t:
                    t[1]["calls"].append((t[2], t[3], t[4], max(0.0, (ms - t[0]) / 60000), 1 if x.get("is_error") == "1" else 0, 0))
            elif kind == "attachment" and x.get("subtype") == "hook_blocking_error":
                r["blocked"] += 1
    for r in runs.values():
        r["tin"], r["tout"] = sum(m[0] for m in r["msgs"].values()), sum(m[1] for m in r["msgs"].values())
    return savings_runs(list(runs.values()), window)


def savings_study(logs, mode=""):
    """Run the pinned extractor on `logs` for last week only, collapse: an exit code (the preview, or a refusal), or with
    --show or --yes the body cmd_savings shows or sends."""
    if not os.path.isdir(logs) or not os.access(logs, os.R_OK | os.X_OK):
        print("That logs folder was not found or cannot be read here. Nothing was run or sent.")
        return 1
    week, start, end = savings_last_week(time.time())
    tmp = tempfile.mkdtemp(prefix="dds-study-")
    try:
        out = os.path.join(tmp, "study.csv")
        try:
            env = dict(os.environ, STUDY_EXTRACT_CAP_BYTES=str(STUDY_TOTALS_CAP))  # the child's environment only
            p = subprocess.run([sys.executable, "-I", STUDY_EXTRACT, "--logs", logs, "--out", out, "--since", week],
                               capture_output=True, timeout=1800, cwd=tmp, env=env)
            if p.returncode == 0 and b"Your file starts at" in p.stdout + p.stderr:
                body = "large"  # the extractor still trimmed: the week is not whole
            else:
                body = study_totals(out, (start, end)) if p.returncode == 0 and os.path.isfile(out) else False
        except (OSError, subprocess.SubprocessError, ValueError):
            body = False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)  # F3: the CSV holds salted keys; it never stays
    if body is False:
        print(STUDY_NOT_RUN)
        return 1
    if body == "large":
        print(STUDY_TOO_LARGE)
        return 1
    if body is None:
        print(f"The study did not run: the log reader wrote another header version (this dds reads version "
              f"{STUDY_EXTRACT_HEADER_VERSION}). Nothing was sent; type dds self-update.")
        return 1
    if mode:
        return body
    weeks = sorted({r["week"] for r in body["totals"]})
    print(f"The study read {sum(r['runs'] for r in body['totals'])} helper runs into {len(body['totals'])} total rows, "
          f"weeks of {', '.join(weeks) or 'none'}.")
    print("Nothing has been sent. Type the same command with --show to see them, or --yes to send them.")
    return 0


def cmd_time(args):
    """`dds time study [--show|--yes]`: savings_study on this computer's Claude Code logs (XLI-1265's name)."""
    if not args or args[0] != "study" or len(args) > 2 or set(args[1:]) - {"--show", "--yes"}:
        print("Usage: dds time study [--show|--yes]\n  The savings study of this computer's Claude Code logs (dds savings --logs).")
        return 0 if args[:1] in (["-h"], ["--help"], ["help"]) else 1
    return cmd_savings(["--logs", os.path.join(CLAUDE_DIR, "projects")] + args[1:])
