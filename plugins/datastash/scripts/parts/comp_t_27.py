# XLI-1172d (XLI-1172 cut 2b card A, behind dogfood_on("process-steps")): owner asks and decision rows. A turn that ends on an ask
# (the last text ends in "?", or holds 2+ numbered or lettered option lines, or one of AskUserQuestion, ExitPlanMode, a status
# set with asks) upserts one "Owner asks" row {ask_id, agent, at, week, via, scope_kind, scope, options, rec, text_sha256}; the
# person's typed reply within 24 hours (or the exact pick of an ask tool) upserts one row of the EXISTING "Owner decisions" tab
# {decision_id "H-<ask_id>", date, scope, covers, recorded_by "hook", ask_id, week, owner_words}. The text is read ON THIS COMPUTER;
# no text field leaves, except owner_words, only for the owner's own account (the dogfood flag "owner-words"): any other account
# sends "sha256:<hash>" in its place. The hooks only write a local note and start the background run (one post per hook, kind
# "ask" or "decision", handled in cmd_step_facts). A tab or column the workbook lacks refuses the row: nothing is written and
# nothing else changes. Fails open everywhere.
OWNER_ASKS_TAB, OWNER_DECISIONS_TAB = "Owner asks", "Owner decisions"
OWNER_WORDS_FEATURE = "owner-words"
OWNER_ASK_FILE = "owner-ask-"
OWNER_PREV_FILE = "owner-prev-"  # XLI-1172e: the last answered ask of a session (ids and time only), for the next ask's re-check
OWNER_ASK_HOURS = 24
OWNER_WORDS_CAP = 2000
OWNER_TOOLS = ("AskUserQuestion", "ExitPlanMode")
OWNER_OPT_RE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:\(?\d{1,2}[.)]|\(?[A-Za-z][.)])[ \t]+\S", re.M)
OWNER_REC_RE = re.compile(r"\b(?:i recommend|my recommendation|recommend|my pick|i'd go with|i would go with|default)\b", re.I)
OWNER_YES = frozenset(("y", "yes", "yep", "yeah", "ok", "okay", "sure", "approved", "approve", "go", "go ahead", "do it",
                       "send it", "sounds good", "yes please", "looks good"))
OWNER_NO = frozenset(("n", "no", "nope", "nah", "no thanks", "don't", "do not"))


def _owner_cards(text):
    """The sorted distinct card ids in the text (the held-card shape: "xli-3" -> "XLI-3")."""
    out = set()
    for m in HELD_CARD_RE.finditer(text if isinstance(text, str) else ""):
        if m.group(2).lower() not in TPC_NOT_CARD:
            out.add(f"{m.group(1) + '-' if m.group(1) else ''}{m.group(2).upper()}-{int(m.group(3))}")
    return sorted(out)


def _owner_scope(text, inp):
    """(scope_kind, scope): the card ids in the ask, else the session's held card, else "topic"."""
    ids = _owner_cards(text)
    if ids:
        return ("card" if len(ids) == 1 else "batch"), ",".join(ids)
    try:
        c = card_of_session(project_of(inp))
    except Exception:  # noqa: BLE001
        c = None
    return ("session", c) if c else ("topic", "topic")


def _owner_path(sid):
    return os.path.join(STATE, OWNER_ASK_FILE + sid)


def _owner_sid(inp):
    sid = inp.get("session_id")
    return sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None


def _owner_ask_of(text):
    """(options, rec) when the text is an ask (ends in "?" or has 2+ option lines), else None."""
    if not isinstance(text, str) or not text.strip():
        return None
    n = len(OWNER_OPT_RE.findall(text))
    if not (text.rstrip().rstrip("*_`\"')]").endswith("?") or n >= 2):
        return None
    return (n if n >= 2 else 0), ("yes" if OWNER_REC_RE.search(text) else "no")


def _owner_open(inp, via, text, options, rec):
    """Keep the open ask in this session's local note and start the one background post (no text in either)."""
    sid = _owner_sid(inp)
    if sid is None or not _helper_kept(inp):
        return
    kind, scope = _owner_scope(text, inp)
    th = _sha(text)
    ask_id = "A-" + _sha(sid + th)[:12]
    now = time.time()
    ensure_dirs()
    write_private(_owner_path(sid), json.dumps({"ask_id": ask_id, "scope": scope, "at": now, "via": via, "options": options}))
    pp = os.path.join(STATE, OWNER_PREV_FILE + sid)
    prev = read_json(pp, None) if os.path.exists(pp) else None
    _drop(pp)
    _step_spawn(inp, {"kind": "ask", "prev": prev if isinstance(prev, dict) else None, "row": {"ask_id": ask_id, "at": _step_now(), "week": ci_iso_week(time.time()), "via": via,
                                             "scope_kind": kind, "scope": scope, "options": options, "rec": rec,
                                             "text_sha256": th}})


def _owner_take(inp, via_in=None):
    """The open ask of this session (and drops its note), or None when none, too old, or not of via_in."""
    sid = _owner_sid(inp)
    if sid is None:
        return None
    path = _owner_path(sid)
    kept = read_json(path, None) if os.path.exists(path) else None
    if not isinstance(kept, dict) or not isinstance(kept.get("ask_id"), str):
        return None
    if via_in is not None and not via_in(kept.get("via")):
        return None
    _drop(path)
    at = kept.get("at")
    if not isinstance(at, (int, float)) or time.time() - at > OWNER_ASK_HOURS * 3600:
        return None
    return kept


def _owner_decide(inp, kept, covers, words=None):
    row = {"decision_id": "H-" + kept["ask_id"], "date": time.strftime("%Y-%m-%d", time.gmtime()), "scope": kept.get("scope") or "topic",
           "covers": covers, "recorded_by": "hook", "ask_id": kept["ask_id"], "week": ci_iso_week(time.time())}
    if words is not None:
        row["owner_words"] = words
    at = kept.get("at") if isinstance(kept.get("at"), (int, float)) else time.time()
    info = {"ask_id": kept["ask_id"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)), "week": ci_iso_week(at),
            "scope": kept.get("scope") or "topic"}
    sid = _owner_sid(inp)
    if sid is not None:  # XLI-1172e: the next ask of this session re-checks this one's after-answer motions once more
        ensure_dirs()
        write_private(os.path.join(STATE, OWNER_PREV_FILE + sid), json.dumps(info))
    _step_spawn(inp, {"kind": "decision", "row": row, "ask": info})


def _owner_covers(prompt, options):
    p = prompt.strip()
    low = p.lower().rstrip(".!")
    if low in OWNER_YES:
        return "yes"
    if low in OWNER_NO:
        return "no"
    m = re.fullmatch(r"(?:option\s+)?(\d{1,2}|[a-z])[.)]?", low)
    if m:
        v = m.group(1)
        if v.isdigit() and 1 <= int(v) <= (options or 99):
            return f"picked {int(v)}"
        if v.isalpha() and options and ord(v) - 96 <= options:
            return f"picked {v.upper()}"
    return "free text"


def owner_stop(inp):
    """Stop (the person's own session): the last text is an ask. Starts one background post."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "Stop" or inp.get("agent_id"):
        return
    text = inp.get("last_assistant_message")
    if not isinstance(text, str):
        tp = inp.get("transcript_path")
        text = _last_assistant_text(tp) if isinstance(tp, str) and _transcript_ok(tp, inp.get("session_id")) else ""
    got = _owner_ask_of(text)
    if got is not None:
        _owner_open(inp, "chat", text, got[0], got[1])
        return
    sid = _owner_sid(inp)
    if sid is None:
        return
    path = _owner_path(sid)
    kept = read_json(path, None) if os.path.exists(path) else None
    if not isinstance(kept, dict):
        return
    # a non-ask Stop clears only a chat ask (opened at an earlier turn's end); a status or tool ask opened in this turn survives,
    # and the person's next prompt drops any such ask left from an earlier turn
    if kept.get("via") == "chat":
        _drop(path)


def _owner_labels(ti):
    qs = ti.get("questions") if isinstance(ti, dict) else None
    q = qs[0] if isinstance(qs, list) and qs and isinstance(qs[0], dict) else {}
    return [str(o.get("label") if isinstance(o, dict) else o) for o in q.get("options") or []], str(q.get("question") or "")


def owner_tool(inp):
    """PreToolUse: an ask tool opens the ask; PostToolUse and PostToolUseFailure: its exact answer. Local checks first."""
    if not isinstance(inp, dict) or inp.get("agent_id"):
        return
    ev, name, ti = inp.get("hook_event_name"), str(inp.get("tool_name") or ""), inp.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    status = name.endswith("__ledger_agent_status")
    if name not in OWNER_TOOLS and not status:
        return
    if ev == "PreToolUse":
        if name == "AskUserQuestion":
            labels, q = _owner_labels(ti)
            _owner_open(inp, name, q, len(labels), "yes" if any("recommended" in x.lower() for x in labels) else "no")
        elif name == "ExitPlanMode":
            _owner_open(inp, name, str(ti.get("plan") or ""), 2, "no")
        elif ti.get("action") == "set" and isinstance(ti.get("asks"), list) and ti["asks"]:
            first = ti["asks"][0] if isinstance(ti["asks"][0], dict) else {}
            opts = first.get("options")
            _owner_open(inp, "status", json.dumps(ti["asks"], sort_keys=True), len(opts) if isinstance(opts, list) else 0,
                        "yes" if any(isinstance(a, dict) and a.get("default") for a in ti["asks"]) else "no")
        return
    if ev not in ("PostToolUse", "PostToolUseFailure") or status:
        return
    kept = _owner_take(inp, lambda v: v == name)
    if kept is None:
        return
    if name == "ExitPlanMode":
        _owner_decide(inp, kept, "no" if ev == "PostToolUseFailure" else "yes")
        return
    labels, _q = _owner_labels(ti)
    resp = inp.get("tool_response")
    ans = [str(v) for v in (resp.get("answers") or {}).values()] if isinstance(resp, dict) and isinstance(resp.get("answers"), dict) else []
    hay = json.dumps(resp, default=str)
    pick = next((i + 1 for i, lb in enumerate(labels) if lb in ans), None) or next((i + 1 for i, lb in enumerate(labels) if lb and lb in hay), None)
    _owner_decide(inp, kept, f"picked {pick}" if pick else "free text")


def owner_prompt(inp):
    """UserPromptSubmit: the person's typed reply to this session's open chat or status ask."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") not in (None, "UserPromptSubmit") or not _person_prompt(inp):
        return
    sid = _owner_sid(inp)
    if sid is None or not os.path.exists(_owner_path(sid)) or gate_refused(inp.get("prompt")):
        return  # no open ask, or not typed by the person (headless, sdk, nested, started, argv): never a decision
    kept = _owner_take(inp, lambda v: v in ("chat", "status"))
    if kept is None:
        _drop(_owner_path(sid))  # a tool ask left from an earlier turn
    else:
        _owner_decide(inp, kept, _owner_covers(inp["prompt"], kept.get("options")), inp["prompt"])


def owner_post(agent, key, job):
    """The background run's post of one job (flag asked here; the words stay only when the owner-words flag is on for this account)."""
    row = job.get("row")
    if not isinstance(row, dict) or job.get("kind") not in ("ask", "decision") or not dogfood_on(HELPER_FEATURE):
        return
    row = dict(row)
    if job["kind"] == "ask":
        row["agent"] = str(agent.get("slug") or agent.get("name") or "")[:64]
        tab, keycol = OWNER_ASKS_TAB, "ask_id"
    else:
        tab, keycol = OWNER_DECISIONS_TAB, "decision_id"
        words = row.get("owner_words")
        if isinstance(words, str):
            row["owner_words"] = words[:OWNER_WORDS_CAP] if dogfood_on(OWNER_WORDS_FEATURE) else "sha256:" + _sha(words)
    _helper_post(agent, key, tab, keycol, row)
    # XLI-1172e: the motions checked against this ask (rules from the Motions tab); after his answer, and at his next ask,
    # the after-answer ones are checked again (same check_id, so the row moves from cant-tell to yes or no)
    todo = []
    if job["kind"] == "ask":
        todo = [(row, "ask"), (job.get("prev"), "next")]
    elif isinstance(job.get("ask"), dict):
        todo = [(job["ask"], "answer")]
    for ask, stage in todo:
        try:
            if isinstance(ask, dict) and isinstance(ask.get("ask_id"), str):
                motions_check(agent, key, ask, stage)
        except Exception:  # noqa: BLE001
            pass
