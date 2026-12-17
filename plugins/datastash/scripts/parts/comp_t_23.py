# XLI-1139a (XLI-1132 F7, behind dogfood_on("process-steps")): before an Agent or Task call starts its helper, in a
# folder whose own agent is kept (not main, off or private), one "Helper runs" row goes to the agent's own workbook:
# helper (the call's tool_use_id), card, step, role, model, the brief's sha256, started and gate (started or refused).
# A brief with a line "dds-step: <CARD> <step>" first upserts that step's row in "Card steps" (or DATASTASH_STEP_TAB);
# a row the workbook's hard rules refuse (rule_broken) refuses the helper with datastash's own reason, and an unknown
# step word refuses it with HELPER_STEP_LINE. No brief or description text leaves the computer. Any other failure lets
# the helper start (fails open). XLI-1139b: when the helper stops (SubagentStop, found by the sha256 of its transcript's
# first prompt), the same step row gets ended, head and result; never a block. A refused read of the step tab (403,
# 404) says so to the AI once per session.
HELPER_FEATURE = "process-steps"
HELPER_TAB = "Helper runs"
HELPER_STEPS = ("check-first", "plan", "plan-review", "trial", "tests", "build", "review", "prove", "research", "chore")
HELPER_STEP_RE = re.compile(r"^[ \t]*dds-step:[ \t]*(\S+)[ \t]+(\S+)[ \t]*$", re.M)
HELPER_STEP_LINE = ("datastash: the brief's dds-step line must be \"dds-step: <CARD> <step>\", the step one of: "
                    + ", ".join(HELPER_STEPS) + ". The helper was not started.")
HELPER_TAB_NOTE = ("datastash: this helper's step was not recorded (the step tab can't be written from this agent yet); "
                   "the helper started.")


def _helper_kept(inp):
    """True when this hook's folder is kept and its session is not the person's main (local checks only: no call, no
    flag ask), so a folder or session the person kept out never makes the plugin call datastash."""
    here = project_of(inp)
    me = this_session(inp)
    return bool(here) and not (off_here(inp) or private_here(inp) or not consent_for(here) or main_root(here)
                               or is_main_session(me) or main_marked(me["sid"]))


def _helper_agent(inp):
    """(agent, key) of this hook's folder agent (never the person)."""
    agent, key, _here = _held_agent(inp, any_call=True)  # the held-card gate's own lookup (key code stays in main)
    return (agent, key) if agent is not None else (None, None)


def _helper_post(agent, key, tab, keycol, row):
    """One keyed row upsert; the row's result ({outcome, reason?}), or {} when the answer has none."""
    got = api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                   body={"workbook_id": agent["workbook_id"], "tab": tab, "key": keycol, "rows": [row]})
    res = got.get("row_results") if isinstance(got, dict) else None
    return res[0] if isinstance(res, list) and res and isinstance(res[0], dict) else {}


HELPER_PEND = "helper-pend-"  # XLI-1139b: one local note per started step row (brief sha256, then the call id's hash)
HELPER_VERDICT_RE = re.compile(r"^(?:opus review|plan review): (?:PASS|FAIL) at \S.*$")
HELPER_HEAD_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")


def _helper_pend(prompt, tid, step_id):
    """Keep the step row's id until the helper stops (the stop finds it by the brief's sha256; no text is kept)."""
    ensure_dirs()
    write_private(os.path.join(STATE, HELPER_PEND + hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:32]
                               + "-" + hashlib.sha256(tid.encode()).hexdigest()[:16]), json.dumps({"step_id": step_id}))


def _helper_prompt(path):
    """The first prompt in a subagent's transcript (read here in memory), or ""."""
    p = _jobs_file_ok(path)
    try:
        with open(p, "rb") as f:
            for _ in range(50 if p else 0):
                try:
                    e = json.loads(f.readline() or b"x")
                except ValueError:
                    continue
                msg = e.get("message") if isinstance(e, dict) and e.get("type") == "user" else None
                c = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(c, list):
                    c = "".join(str(x.get("text") or "") for x in c if isinstance(x, dict))
                if isinstance(c, str):
                    return c
    except OSError:
        pass
    return ""


def helper_finish(inp):
    """SubagentStop (XLI-1139b): the helper's step row gets ended, head (a 40-hex sha in the last message's first line)
    and result (that line when it is a review verdict form, else "other"). Never a block: a rule refusal is told to the
    parent at its next tool call. Raises on what it can't tell (the hook goes on; the note stays for a later stop)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "SubagentStop":
        return
    if not _helper_kept(inp) or not dogfood_on(HELPER_FEATURE):
        return
    prompt = _helper_prompt(inp.get("agent_transcript_path"))
    mine = sorted((os.path.getmtime(os.path.join(STATE, n)), n) for n in os.listdir(STATE)
                  if prompt and n.startswith(HELPER_PEND + hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:32]))
    agent, key = _helper_agent(inp) if mine else (None, None)
    if agent is None:
        return
    note = os.path.join(STATE, mine[0][1])
    sid_ = read_json(note, {}).get("step_id")
    last = inp.get("last_assistant_message") if isinstance(inp.get("last_assistant_message"), str) else ""
    first = (last.strip().splitlines() or [""])[0].strip()
    row = {"step_id": sid_, "ended": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "result": _clean(first, 200) if HELPER_VERDICT_RE.match(first) else "other"}
    head = HELPER_HEAD_RE.search(first)
    if head:
        row["head"] = head.group(0)
    if not isinstance(sid_, str):
        return
    res = _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id", row)
    _drop(note)
    reason = res.get("reason") if res.get("outcome") == "refused" else None
    if isinstance(reason, str) and reason.startswith("rule_broken") and this_session(inp)["sid"]:
        add_outcome(this_session(inp)["sid"], "datastash: " + _clean(reason, 500))


def helper_gate(inp):
    """PreToolUse of an Agent or Task call: the deny for a refused step, else None; HELPER_TAB_NOTE (a str) once per
    session when the step tab refused the write itself. Raises on what it can't tell (the hook lets the helper start)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse" or inp.get("tool_name") not in SPAWN_TOOLS:
        return None
    tid, ti = inp.get("tool_use_id"), inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    if not (isinstance(tid, str) and tid) or not _helper_kept(inp) or not dogfood_on(HELPER_FEATURE):
        return None
    agent, key = _helper_agent(inp)
    if agent is None:
        return None
    prompt = ti.get("prompt") if isinstance(ti.get("prompt"), str) else ""
    m = HELPER_STEP_RE.search(prompt)
    card = held_card(m.group(1)) if m else held_card(ti.get("description"))
    step = m.group(2) if m else ""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    deny = note = None
    if m and (card is None or step not in HELPER_STEPS):
        deny = HELPER_STEP_LINE
    elif m:
        tab = os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT
        try:
            res = _helper_post(agent, key, tab, "step_id", {"step_id": f"{card}/{step}/{tid}", "card": card, "step": step,
                                                            "started": now, "note": f"helper {tid}"})
            if res.get("outcome") != "refused":
                _helper_pend(prompt, tid, f"{card}/{step}/{tid}")
        except ApiError as e:
            if e.status not in (403, 404):
                raise
            res, mark = {}, os.path.join(STATE, f"helper-tab-told-{this_session(inp)['sid'] or 'none'}")
            if not os.path.exists(mark):
                ensure_dirs()
                write_private(mark, "1")
                note = HELPER_TAB_NOTE
        reason = res.get("reason") if res.get("outcome") == "refused" else None
        if isinstance(reason, str) and reason.startswith("rule_broken"):
            deny = "datastash: " + _clean(reason, 500)
    try:  # a failed record never changes the answer (a refusal stands; anything else lets the helper start)
        _helper_post(agent, key, HELPER_TAB, "helper", {
            "helper": tid, "card": card or "", "step": step if step in HELPER_STEPS else "",
            "role": _clean(ti.get("subagent_type"), 64) or "", "model": _clean(ti.get("model"), 64) or "inherit",
            "brief_sha256": hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest(), "started": now,
            "gate": "refused" if deny else "started"})
    except Exception:  # noqa: BLE001
        pass
    if deny:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": deny}}
    return note
