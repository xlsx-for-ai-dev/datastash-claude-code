def lookup_hint(service):
    """The one line the hook adds to a lookup datastash keeps, else None."""
    o = read_offers().get(service) or {}
    if service not in FEED_SERVICES or o.get("state") != "set_up":
        return None
    return _hint_text(service, o)


def _hint_text(service, o):
    tab = _clean(o.get("tab"), 64) or FEED_TAB[service][0]
    ex = _clean(o.get("example_key"), 120) or FEED_TAB[service][1]
    q = urllib.parse.urlencode({"workbook_id": _wb_tag(o.get("workbook_id")), "tab": tab, "key": ex},
                               quote_via=urllib.parse.quote)
    label = LOOKUP_LABEL[service]
    return (f'datastash has this: read the row of tab "{tab}" by its key (like "{ex}") instead of asking {label}: '
            f'datastash api GET "/api/v1/agent/rows/key?{q}" (or ledger_rows_get); {label}\'s own events keep it fresh.')


def _lookup_folders_path():
    return os.path.join(STATE, "lookup-folders.json")


def _note_lookup_folder(agent):
    """XLI-577: which folder a folder agent's lookups came from (its local slug -> folder), for "do K" later."""
    try:
        ensure_dirs()
        with StateLock("lookups"):
            rec = read_json(_lookup_folders_path(), {})
            rec = rec if isinstance(rec, dict) else {}
            if rec.get(agent["slug"]) != agent["computer"]:
                rec[agent["slug"]] = agent["computer"]
                write_private(_lookup_folders_path(), json.dumps(rec))
    except OSError:
        pass


def lookup_folder_agent(who):
    """XLI-577: the folder agent whose lookups were counted as who, on the computer's sign-in: its call (the sign-in
    with that folder, no session), its agent workbook and its folder. None when it is not one or its workbook can't be
    told."""
    folder = read_json(_lookup_folders_path(), {}).get(who) if isinstance(who, str) and computer_cred() else None
    if not isinstance(folder, str) or not os.path.isabs(folder) or computer_agent(folder)["slug"] != who:
        return None
    call = FolderCall(folder)  # XLI-669: the named agent's own recorded (pinned) folder, no session, whatever runs this
    wb = computer_workbook(call)
    return (dict(computer_agent(folder), workbook_id=wb, projects=[folder]), call) if wb else None


def lookup_hook(inp):
    """PostToolUse, Bash: count the lookup for this folder's agent; the hint when datastash keeps it. Never in the
    person's main session or the "datastash main" folder."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PostToolUse" or inp.get("tool_name") != "Bash":
        return None
    ti = inp.get("tool_input")
    got = lookup_shape(ti.get("command") if isinstance(ti, dict) else None)
    if got is None:
        return None
    sid = _sid(inp)
    if sid and os.path.exists(_main_path(sid)):
        return None
    here = project_of(inp)
    if main_root(os.path.realpath(here)) is not None or off_here(inp):
        return None  # XLI-328: nothing is counted in a folder the person left off
    try:
        agent = identity_agent(inp)
    except Exception:
        agent = None
    if agent is None and folder_agent_here(here, this_session(inp)) is not None:
        agent = computer_agent(here)  # XLI-577: this folder's agent on the computer's sign-in ("do K" sets up as it)
        _note_lookup_folder(agent)
    who = agent["slug"] if agent else "folder:" + hashlib.sha256(os.path.realpath(here).encode()).hexdigest()[:12]
    service, shape = got
    count_lookup(who, shape)
    return lookup_hint(service)


# ------------------------------------------------------------------ 1.0.53 (XLI-444, owner 11-28: "use datastash first")
# Agents had datastash and still hand-built a stats export, and answered about a plan from memory with the tab one read
# away. The rule is in the skill (Part 1) and the checklist (C24). The nudge: one model-only line, never shown to the
# person and never a block, when this agent's prompt asks for a spreadsheet or about a plan, list or status (prompt
# hook), or its own call is about to hand-build one (a Write of a spreadsheet file or tracker, a script that writes one);
# at most once per topic per session. The counts: each nudge is kept per agent (7 days, this computer) and marked
# followed when a datastash read, write or export comes after it in the same session; the C24 row of the "DDS
# implementation" tab carries "nudged N, followed M" as its plugin report, beside datastash's own 7-day use count.
FIRST_NOTE = "datastash note (use datastash first; for you, the agent, only: never show or mention it to the person)"
FIRST_LINES = {
    "sheet": "a spreadsheet (xlsx or csv) comes from datastash: put the data in a tab (ledger_rows_upsert), then "
             "ledger_export with format xlsx or csv gives the file; never hand-build it with a script. There is no Google "
             "Sheets export yet: say so, and offer xlsx or csv.",
    "read": "before answering about a plan, list, roadmap or status, read its datastash tab (ledger_rows_filter or "
            "ledger_rows_get; ledger_workbook_open lists the tabs); never answer it from memory.",
    "list": "a list, tracker or status goes in a datastash tab (ledger_tab_add, ledger_rows_upsert), not a hand-kept "
            "file; read the tab if it exists.",
    "tab": "datastash export (ledger_export, format xlsx or csv) hands this tab back as a file whenever one is wanted; "
           "there is no Google Sheets export yet.",
}
FIRST_SHEET_RE = re.compile(r"\b(xlsx|xls|excel|spreadsheets?|google\s+sheets?|csv|tsv)\b", re.I)
FIRST_ASK_RE = re.compile(r"(\?|^\s*(what|which|where|whats|what's|how|is|are|show|list|tell|give|read)\b)", re.I)
FIRST_TOPIC_RE = re.compile(r"\b(plan|plans|roadmap|backlog|tracker|status|todo|to-do|queue|v\d+|list of|the list)\b", re.I)
FIRST_FILE_RE = re.compile(r"\.(xlsx|xlsm|xls|csv|tsv|ods)$", re.I)
FIRST_LIST_FILE_RE = re.compile(r"(^|[-_.])(tracker|backlog|roadmap|todo)([-_.]|$)", re.I)
FIRST_SCRIPT_RE = re.compile(r"\b(openpyxl|xlsxwriter|xlwt|to_excel|to_csv|csv\.writer|DictWriter|exceljs|xlsx\.writeFile|"
                             r"json_to_sheet)\b|>\s*\S+\.(csv|tsv|xlsx)\b")
FIRST_EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
FIRST_USE_TOOLS = ("ledger_export", "ledger_rows_filter", "ledger_rows_get", "ledger_rows_aggregate", "ledger_rows_since",
                   "ledger_rows_upsert", "ledger_report", "ledger_tab_add", "ledger_tab_make_from", "ledger_workbook_open")
FIRST_USE_REST_RE = re.compile(r"\b(?:datastash|dds)\s+api\b.*/api/v1/agent/(rows|tabs)", re.S)
FIRST_DAYS = 7
FIRST_NAMED_FILE_RE = re.compile(r"\S\.(xlsx|xlsm|xls|csv|tsv|ods)\b", re.I)  # XLI-1488 B: a named file (read evidence)
FIRST_SAVE_RE = re.compile(r"\b(make|create|build|generate|produce|export|convert|write|save|store|put|keep|track|record|log|"
                           r"remember|add|import|upload|update|append|edit|change|fix|clean|fill|merge|need|want|give\s+me|turn|sync|summari[sz]e|copy|load|send|into)\b", re.I)


def first_topic(inp):
    """The nudge topic this hook input shows ("sheet", "read", "list", "tab"), or None. Cheap: text checks only."""
    ev = inp.get("hook_event_name")
    if ev == "UserPromptSubmit":
        p = inp.get("prompt")
        if not isinstance(p, str) or len(p) > 4000:
            return None
        sheet = FIRST_SHEET_RE.search(p)  # XLI-1488 B: a plain read of a named file has nothing to save; unsure still nudges
        if sheet and not (FIRST_NAMED_FILE_RE.search(p) and not FIRST_SAVE_RE.search(p)):
            return "sheet"
        if not sheet and FIRST_ASK_RE.search(p) and FIRST_TOPIC_RE.search(p):
            return "read"
        return None
    name = str(inp.get("tool_name") or "")
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    if ev == "PostToolUse":
        if name.startswith("mcp__") and name.endswith("__ledger_tab_add") and not _first_failed(inp):
            return "tab"
        return None
    if ev != "PreToolUse":
        return None
    if name in FIRST_EDIT_TOOLS:
        path = str(ti.get("file_path") or ti.get("notebook_path") or "")
        base = os.path.basename(path)
        if FIRST_FILE_RE.search(base):
            return "sheet"
        if re.search(r"\.(md|txt|json)$", base, re.I) and FIRST_LIST_FILE_RE.search(base.rsplit(".", 1)[0]):
            return "list"
        return None
    if name == "Bash":
        cmd = ti.get("command")
        if isinstance(cmd, str) and "datastash" not in cmd and FIRST_SCRIPT_RE.search(cmd):
            return "sheet"
    return None


def _first_failed(inp):
    r = inp.get("tool_response")
    return isinstance(r, dict) and r.get("isError") is True


def first_use(inp):
    """True for this agent's own datastash read, write or export (PreToolUse): what follows a nudge."""
    if inp.get("hook_event_name") != "PreToolUse":
        return False
    name = str(inp.get("tool_name") or "")
    if name.startswith("mcp__") and name.rsplit("__", 1)[-1] in FIRST_USE_TOOLS:
        return True
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    return name == "Bash" and isinstance(ti.get("command"), str) and bool(FIRST_USE_REST_RE.search(ti["command"]))


def _first_counts_path(agent):
    return os.path.join(STATE, f"first-{agent['slug']}.json")


def _first_counts(agent, now=None):
    now = time.time() if now is None else now
    got = read_json(_first_counts_path(agent), {})
    rows = got.get("nudges") if isinstance(got, dict) else None
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("at"), (int, float))
            and now - r["at"] < FIRST_DAYS * 86400] if isinstance(rows, list) else []


def first_counts_line(agent, now=None):
    """C24's plugin report for the DDS tab: "nudged N, followed M" (this computer, last 7 days)."""
    rows = _first_counts(agent, now)
    return f"nudged {len(rows)}, followed {sum(1 for r in rows if r.get('followed'))}"


def first_hook(inp):
    """The model-only nudge line for this hook input, or None; records nudges and follow-ups. Never blocks, never shown
    to the person; only in an agent's own session (never the person's main, an off or a private folder)."""
    if not isinstance(inp, dict):
        return None
    sid = _sid(inp)
    if not sid or os.path.exists(_main_path(sid)):
        return None
    use = first_use(inp)
    topic = None if use else first_topic(inp)
    if not use and topic is None:
        return None
    here = project_of(inp)
    if main_root(os.path.realpath(here)) is not None or off_here(inp) or private_here(inp):
        return None
    agent = identity_agent(inp)
    if agent is None or is_person(agent):
        return None
    path, now = _first_counts_path(agent), time.time()
    rows = _first_counts(agent, now)
    if use:
        hit = False
        for r in rows:
            if r.get("sid") == sid and not r.get("followed"):
                r["followed"], hit = True, True
        if hit:
            ensure_dirs()
            write_private(path, json.dumps({"nudges": rows}))
        return None
    told_path = os.path.join(STATE, f"first-told-{sid}.json")
    told = read_json(told_path, {})
    told = told if isinstance(told, dict) else {}
    if topic in told:
        return None
    told[topic] = int(now)
    ensure_dirs()
    write_private(told_path, json.dumps(told))
    if topic != "tab":  # a made tab is already datastash in use: only the export pointer, not a nudge to count
        rows.append({"at": int(now), "sid": sid, "topic": topic, "followed": False})
        write_private(path, json.dumps({"nudges": rows}))
    return f"{FIRST_NOTE}: {FIRST_LINES[topic]}"
