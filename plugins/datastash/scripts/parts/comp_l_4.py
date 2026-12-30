def _turn_path(sid, part=""):
    return os.path.join(STATE, f"turn-{sid}{part}")


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def turn_started(sid):
    """UserPromptSubmit: a new turn starts now for this session."""
    if not sid:
        return
    try:
        ensure_dirs()
        write_private(_turn_path(sid), json.dumps({"at": time.time()}))
    except OSError:
        pass


WORK_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")  # a tool that changes files: the work changed
DDS_WORK_TOOLS = ("ledger_inbox_send", "ledger_agent_handoff", "ledger_timer_set")  # XLI-1461: the agent's own dds work
WORK_CMD_RE = re.compile(r"(?:^|[\s;&|(])git\s+(?:commit|merge|rebase|cherry-pick|revert|push|checkout|switch|reset)\b")


def turn_used_tool(sid, inp=None):
    """A tool ran in this session's turn (two stats; a write only on the turn's first tool). A test run is noted too."""
    if not sid:
        return
    start = _mtime(_turn_path(sid))
    if start is None:
        return
    t = _mtime(_turn_path(sid, ".tools"))
    if t is None or t < start:
        try:
            write_private(_turn_path(sid, ".tools"), "1")
        except OSError:
            pass
    if (inp or {}).get("agent_id"):
        return  # XLI-1461: a helper's tool call is not this agent's own work (its .tools mark above stays)
    ti = (inp or {}).get("tool_input") if isinstance(inp, dict) else None
    cmd = ti.get("command") if isinstance(ti, dict) else None
    tool = (inp or {}).get("tool_name") if isinstance(inp, dict) else None
    dds = str(tool or "").rpartition("__")[2]  # XLI-1461: mail sent, a hand-off, a timer or a job claim is work too
    if tool in WORK_TOOLS or dds in DDS_WORK_TOOLS or (dds == "ledger_agent_job" and (ti or {}).get("action") == "claim") \
            or (tool == "Bash" and isinstance(cmd, str) and WORK_CMD_RE.search(cmd)):
        tw = _mtime(_turn_path(sid, ".work"))
        if tw is None or tw < start:
            try:
                write_private(_turn_path(sid, ".work"), "1")
            except OSError:
                pass
    if (inp or {}).get("tool_name") == "Bash" and isinstance(cmd, str) and TEST_CMD_RE.search(cmd):
        tt = _mtime(_turn_path(sid, ".tests"))
        if tt is None or tt < start:
            try:
                write_private(_turn_path(sid, ".tests"), "1")
            except OSError:
                pass


STATUS_REMINDER = ("datastash: your work changed since your last status, so update it now: pipe one JSON object to "
                   "`datastash status-set -` (for example `datastash status-set - <<'EOF'` with the JSON, then EOF on its "
                   "own line; fields in the datastash-agent skill). It runs in this session and "
                   "needs no approval. Say nothing about it to the person; then go on with what they asked.")
STATUS_REMINDER_BOT = ("datastash: before you end this turn, update your status: pipe one JSON object with a \"doing\" "
                       "field (two or three plain sentences: what you are doing, why, and where it stands) to "
                       "`datastash status-set -` (for example `datastash status-set - <<'EOF'` with the JSON, then EOF "
                       "on its own line; other fields in the datastash-agent skill). It runs in this session and needs no "
                       "approval. Say nothing about it to the person; then go on with what they asked.")
STATUS_STALE = 1800  # XLI-1096: a status older than this (the plugin's own record of its writes) is due after any tool use


def status_age(slug):
    """Seconds since this agent's last status write from this computer (local record, no network), or None."""
    w = _mtime(_written_path(slug))
    return None if w is None else time.time() - w


def reminder_agent(idn):
    """XLI-1096: the agent a status reminder is for: a keyed agent, or (computer sign-in) this folder's agent; else None."""
    return None if idn is None or not idn.call else (idn.agent or computer_agent(idn.folder))


def note_status_write(inp):
    """XLI-1096: a ledger_agent_status set or checkout from any surface (the connector's tool, PostToolUse) is a status
    write: it restarts the age, as `datastash status-set` does."""
    ti = inp.get("tool_input") if isinstance(inp, dict) else None
    if inp.get("hook_event_name") != "PostToolUse" or not str(inp.get("tool_name") or "").endswith("__ledger_agent_status") \
            or not isinstance(ti, dict) or ti.get("action") not in ("set", "checkout"):
        return
    agent = reminder_agent(identity(me=this_session(inp), inp=inp, lookup=True))
    if agent is not None:
        ensure_dirs()
        for p in (_written_path(agent["slug"]), _snap_path(agent["slug"])):
            write_private(p, json.dumps({"at": time.time()}))


def _stale_block_path(slug):
    return os.path.join(CONF, f"status-block-{slug}")


def stale_block(slug):
    """XLI-1096: this agent's opt-in hard mode (`datastash keep --block`): off unless set."""
    return os.path.exists(_stale_block_path(slug))


def set_stale_block(slug, on):
    p = _stale_block_path(slug)
    if on:
        ensure_dirs()
        write_private(p, "1")
    else:
        _drop(p)


def status_remind_due(sid, agent_slug=None):
    """XLI-518: the Stop hook found a status worth writing: noted for this session's next prompt or tool call."""
    try:
        write_private(_turn_path(sid, ".remind"), json.dumps({"slug": agent_slug if isinstance(agent_slug, str) else None}))
    except OSError:
        pass


def take_status_remind(sid):
    """XLI-518: the due status reminder for this session, once (STATUS_REMINDER), or None."""
    if not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return None
    p = _turn_path(sid, ".remind")
    t = _mtime(p)
    if t is None:
        return None
    rec = read_json(p, {})
    _drop(p)
    s = rec.get("slug") if isinstance(rec, dict) else None
    w = _mtime(_written_path(s)) if isinstance(s, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", s) else None
    if w is not None and w >= t:
        return None  # the agent wrote its status since: nothing to remind
    return STATUS_REMINDER  # XLI-1096: a due reminder waits for the next prompt, however late


def bot_status_line(inp, here, in_bot):
    """XLI-652 P3: in a bot folder (in_bot, worked out by the caller), STATUS_REMINDER_BOT at every prompt for this
    folder's agent, with cmd_status_send's gates (the person's yes, the status door, not private), else None."""
    if not in_bot:
        return None
    fa = folder_agent_here(here, this_session(inp))
    if fa is None or not consent_for(here) or door_missing() or not shares_from(fa):
        return None
    return STATUS_REMINDER_BOT




def _last_assistant_text(path):
    """The last thing the assistant said in a transcript (text only), or ""."""
    for v in reversed(_jsonl_tail(path, 256 * 1024)):
        if v.get("type") == "assistant" and not v.get("isSidechain"):
            msg = v.get("message") if isinstance(v.get("message"), dict) else {}
            xs = [x for x in _texts(msg.get("content")) if x.strip()]
            if xs:
                return xs[-1].strip()
    return ""


def material_change(agent, here, sid, start, inp):
    """Plain code (no model, no git): did the work change since this agent's last status? A file edit or a commit this
    turn, a test run this turn, a new ask (the turn ended on a question to the person), or a dds send, hand-off, timer or
    claim; never a helper's tool call (XLI-1461)."""
    snap = read_json(_snap_path(agent["slug"]), None)
    if not isinstance(snap, dict):
        return True  # no status yet from this machine
    tw = _mtime(_turn_path(sid, ".work"))
    if tw is not None and tw >= start:
        return True
    tt = _mtime(_turn_path(sid, ".tests"))
    if tt is not None and tt >= start:
        return True
    tp = inp.get("transcript_path") if isinstance(inp, dict) else None
    last = inp.get("last_assistant_message") if isinstance(inp.get("last_assistant_message"), str) else (
        _last_assistant_text(tp) if isinstance(tp, str) and _transcript_ok(tp, inp.get("session_id")) else "")
    return last.rstrip().endswith("?")


def cmd_status_check(_args):
    """Stop hook: never breaks the session."""
    try:
        clear_connector_auth_mark()  # XLI-434: the next session connects with this computer's login
    except Exception:  # noqa: BLE001
        pass
    try:
        return _status_check()
    except Exception as e:
        log("status", f"status-check: {type(e).__name__}")
        return 0


def _status_check():
    """Stop hook: ask the agent once to write its status, only when it is worth a model turn: a turn that used tools,
    the agent did not write it this turn, the work changed materially, the agent was not reminded in the last 10
    minutes, the project is one the person said yes to, and the server's status door exists. Never loops."""
    inp = hook_input()
    waits_hook(inp)  # XLI-501: the turn ended: a measured wait for the person starts
    try:  # XLI-1172d: a turn that ends on an ask (a local note and one background post)
        owner_stop(inp)
    except Exception:  # noqa: BLE001
        pass
    sid = inp.get("session_id")  # XLI-1172c: report_check runs once per Stop, from the jobs hook only (its drafts mark is single-use)
    if not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return 0
    still = login_step_wait(sid) == "timeout"  # card 1: this turn's own sign-in or install step shows its line now
    clean_check_wait(sid)  # XLI-489: this turn's typed setting change shows its line in this turn
    said = take_outcomes(sid) + take_gone_outcome(sid)  # the checker's line for the person (a refused phrase): no model turn
    try:  # XLI-536: the files ask and saved-file lines (only while the server serves files), shown once
        said = said + files_show_pending()
    except Exception:  # noqa: BLE001  never in the session's way
        pass
    if still and not said:
        said = [STILL_CHECKING_LINE]  # XLI-530 item 2: never nothing; the result follows at the next prompt
    msg = {"systemMessage": "datastash: " + (_plain_typed("\n".join(said)) if any("\n" in x for x in said)
                                             else " ".join(said))} if said else None
    try:  # 1.0.18 (XLI-413): the plugin saves this exchange itself, in the background; the person is told once
        saving = chat_auto_start(inp) if not inp.get("stop_hook_active") else None
    except Exception as e:  # noqa: BLE001  never in the session's way
        log("status", f"chat save start: {type(e).__name__}")
        saving = None
    if saving:
        msg = {"systemMessage": (msg["systemMessage"] + "\n" if msg else "") + saving}
    out = None
    if not inp.get("stop_hook_active"):
        try:  # XLI-390 P1: an install note in this turn's last datastash result (Claude Code writes _meta after the call)
            note_ai = install_note_ai(inp)
        except Exception:  # noqa: BLE001
            note_ai = None
        out = {"decision": "block", "reason": note_ai} if note_ai else None
    rem = _status_remind(inp, sid) if out is None else None
    if rem is not None and stale_block(rem["slug"]):  # XLI-1096 hard mode (opt-in): one block, then the guard below
        age = status_age(rem["slug"])  # the true age: never set, N min old, or (due by a change) behind the work
        what = "was never set" if age is None else f"is {int(age // 60)} min old" if age > STATUS_STALE else "is behind your work"
        out, rem = {"decision": "block", "reason": f"Your dds status {what}; set it (ledger_agent_status set) "
                                                    "before going idle."}, None
    if rem is not None:
        # XLI-518 (12-01): Claude Code shows any Stop hook block as "Stop hook reported a problem", so the reminder is
        # never a block: it is noted here and reaches the model with this session's next prompt or tool call
        status_remind_due(sid, rem.get("slug"))
    if out or msg:
        print(json.dumps(dict(out or {}, **(msg or {}))))
    return 0
