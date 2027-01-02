# XLI-1139a (XLI-1132 F7, behind dogfood_on("process-steps")): before an Agent or Task call starts its helper, in a
# folder whose own agent is kept (not main, off or private), one "Helper runs" row goes to the agent's own workbook:
# helper (the call's tool_use_id), card, step, role, model, the brief's sha256, started and gate (started or refused).
# A brief with a line "dds-step: <CARD> <step>" first upserts that step's row in "Card steps" (or DATASTASH_STEP_TAB);
# a row the workbook's hard rules refuse (rule_broken) refuses the helper with datastash's own reason, and an unknown
# step word refuses it with HELPER_STEP_LINE. No brief or description text leaves the computer. Any other failure lets
# the helper start (fails open). XLI-1139b: when the helper stops (SubagentStop, found by the sha256 of its transcript's
# first prompt), the same step row gets ended, head and result; never a block. A refused read of the step tab (403,
# 404) says so to the AI once per session. XLI-1161: the row also says brief_role (the prompt's first "ROLE: <word>" line:
# a listed word, "other" or "missing"), and at the stop rules_chars and card_chars (what the helper read of the process
# rows and the card before its first file change); only a listed word and two counts leave the computer; never a block.
HELPER_FEATURE = "process-steps"
HELPER_TAB = "Helper runs"
HELPER_STEPS = ("check-first", "plan", "plan-review", "trial", "tests", "build", "review", "prove", "research", "chore")
HELPER_STEP_RE = re.compile(r"^[ \t]*dds-step:[ \t]*(\S+)[ \t]+(\S+)[ \t]*$", re.M)
HELPER_STEP_LINE = ("datastash: the brief's dds-step line must be \"dds-step: <CARD> <step>\", the step one of: "
                    + ", ".join(HELPER_STEPS) + ". The helper was not started.")
HELPER_TAB_NOTE = ("datastash: this helper's step was not recorded (the step tab can't be written from this agent yet); "
                   "the helper started.")
HELPER_RUNS_NOTE = ("datastash: this helper's start was not recorded (the Helper runs tab can't be written from this agent "
                    "yet); the helper started.")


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


def _helper_post(agent, key, tab, keycol, row, flags=None):
    """One keyed row upsert; the row's result ({outcome, reason?}), or {} when the answer has none. A list in flags gets
    the answer's own soft-rule flags (XLI-1167)."""
    got = api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                   body={"workbook_id": agent["workbook_id"], "tab": tab, "key": keycol, "rows": [row]})
    res = got.get("row_results") if isinstance(got, dict) else None
    if isinstance(flags, list) and isinstance(got, dict) and isinstance(got.get("flagged"), list):
        flags.extend(got["flagged"])
    return res[0] if isinstance(res, list) and res and isinstance(res[0], dict) else {}


HELPER_PEND = "helper-pend-"  # XLI-1139b: one local note per started step row (brief sha256, then the call id's hash)
HELPER_VERDICT_RE = re.compile(r"^(?:opus review|plan review): (?:PASS|FAIL) at \S.*$")
HELPER_HEAD_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")


HELPER_PEND_DAYS = 2  # XLI-1166: a note stays after a stop (a later stop may be the real end); one older than this is swept


def _helper_sweep():
    """Drop the local notes of helpers that never stopped again (by age, as the plugin's other marks are)."""
    for n in os.listdir(STATE):
        try:
            if n.startswith(HELPER_PEND) and time.time() - os.lstat(os.path.join(STATE, n)).st_mtime > HELPER_PEND_DAYS * 86400:
                _drop(os.path.join(STATE, n))
        except OSError:
            pass


def _told_once(inp, kind, text):
    """text the first time in this session for this kind of refusal, else None."""
    mark = os.path.join(STATE, f"{kind}-{this_session(inp)['sid'] or 'none'}")
    if os.path.exists(mark):
        return None
    ensure_dirs()
    write_private(mark, "1")
    return text


def _first_line(text):
    return (text.strip().splitlines() or [""])[0].strip() if isinstance(text, str) else ""


HELPER_LOG = "helper-finish.log"
HELPER_LOG_MAX_BYTES = 48 * 1024
HELPER_LOG_KEEP = 300


def _helper_log(step_id, branch, status, outcome, reason=""):
    """XLI-1217: one line in the local helper log (state dir) for each write outcome and early return of helper_finish: time,
    step_id, branch, HTTP status, row outcome, reason (its first word only). No code, hash, or output text. Never raises."""
    try:
        word = re.sub(r"[^\w.-]", "", (str(reason or "").split(":")[0].split() or [""])[0])[:40]
        line = " ".join([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), _clean(str(step_id or "-"), 120).replace(" ", "_") or "-",
                         re.sub(r"[^\w./-]", "", str(branch or "-"))[:80] or "-", str(status or "-"), outcome, word or "-"]) + "\n"
        ensure_dirs()
        path = os.path.join(STATE, HELPER_LOG)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "a+") as f:
            f.write(line)
            if os.fstat(f.fileno()).st_size > HELPER_LOG_MAX_BYTES:
                f.seek(0)
                keep = "".join(f.read().splitlines(keepends=True)[-HELPER_LOG_KEEP:])
                write_private(path, keep)
    except Exception:  # noqa: BLE001  a log never changes the stop
        pass


def _helper_handback(path):
    """XLI-1166: the LAST SubagentHandback message of a subagent's transcript (a helper's final report goes through that
    call, not last_assistant_message), or None. Read here in memory; the caller keeps only its first line."""
    got = None
    try:
        with open(_jobs_file_ok(path), encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line) if "SubagentHandback" in line else None
                except ValueError:
                    continue
                msg = e.get("message") if isinstance(e, dict) else None
                for x in msg.get("content") if isinstance(msg, dict) and isinstance(msg.get("content"), list) else []:
                    ti = x.get("input") if isinstance(x, dict) and x.get("type") == "tool_use" and str(x.get("name")).endswith("SubagentHandback") else None
                    if isinstance(ti, dict) and isinstance(ti.get("message"), str):
                        got = ti["message"]
    except OSError:
        pass
    return got


def _helper_pend(prompt, tid, step_id, helper=None, sid=None, started=None):
    """Keep the ids of the rows to end until the helper stops (found by the brief's sha256; no text is kept)."""
    ensure_dirs()
    write_private(os.path.join(STATE, HELPER_PEND + hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:32]
                               + "-" + hashlib.sha256(tid.encode()).hexdigest()[:16]),
                  json.dumps({"step_id": step_id, "helper": helper, "sid": sid, "started": started}))


# XLI-1161: the role is the first prompt line "ROLE: <word>"; a word not on the list is sent as "other", no line as
# "missing". At the stop, the characters of the process rows and of the card the helper read before its first file change.
HELPER_ROLES = ("planner", "test-writer", "trial-runner", "builder", "reviewer", "pm")
HELPER_ROLE_RE = re.compile(r"^[ \t]*ROLE:[ \t]*([a-z-]*)", re.M | re.I)
HELPER_RULES_TAB = "one dev process"
HELPER_CARD_RE = re.compile(r"\blinear-card\s+(?:get|comments)\b")
HELPER_SAVED_RE = re.compile(r"output saved to: (\S+)")


def _helper_role(prompt):
    m = HELPER_ROLE_RE.search(prompt)
    word = m.group(1).lower() if m else "missing"
    return word if word in HELPER_ROLES or not m else "other"


def _helper_reads(path):
    """{"rules_chars", "card_chars"} of a subagent's transcript (read here; only the two counts leave)."""
    size, kind, saved = {"rules_chars": 0, "card_chars": 0}, {}, {}
    with open(_jobs_file_ok(path), encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line) if '"tool_' in line else None
            except ValueError:
                continue
            msg = e.get("message") if isinstance(e, dict) else None
            c = msg.get("content") if isinstance(msg, dict) else None
            for x in c if isinstance(c, list) else []:
                if not isinstance(x, dict):
                    continue
                if x.get("type") == "tool_use":
                    name, ti = str(x.get("name")), x.get("input") if isinstance(x.get("input"), dict) else {}
                    if name in ("Edit", "Write", "NotebookEdit"):
                        return size
                    text = json.dumps(ti, ensure_ascii=False)
                    if name.endswith(("ledger_rows_filter", "ledger_rows_get")) and str(ti.get("tab")).lower() == HELPER_RULES_TAB:
                        kind[x.get("id")] = "rules_chars"
                    elif HELPER_CARD_RE.search(str(ti.get("command"))) or name.endswith("__get_issue"):
                        kind[x.get("id")] = "card_chars"
                    else:
                        kind[x.get("id")] = next((k for p, k in saved.items() if p in text), None)
                elif x.get("type") == "tool_result" and kind.get(x.get("tool_use_id")):
                    k, t = kind[x["tool_use_id"]], x.get("content")
                    t = t if isinstance(t, str) else "".join(str(y.get("text") or "") for y in t or [] if isinstance(y, dict))
                    size[k] += len(t)
                    m = HELPER_SAVED_RE.search(t[:500])
                    if m:
                        saved[m.group(1)] = k
    return size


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


# XLI-1210 (XLI-1183e): at a stop whose note's step is review, plan-review or build, the exact first line (build: any hand-back)
# makes one "Job facts" fact: clear for that step (HELD_TIMEOUT), then the post of the post contract with run_id (the Agent call's
# id), verdict (the line, 200 chars at most), verdict_sha and plan_sha256. A clear that fails keeps the note "post pending" (the next
# stop or `dds step` retries); cleared:false drops it (reason told, no retry); a clear that held but a post that did not keeps the
# write-ahead record for the replay, same code. Never a block; only the line, hashes and ids leave.
HELPER_FACT_STEPS = ("review", "plan-review", "build")
HELPER_FACT_REVIEW_RE = re.compile(r"opus review: (?:PASS|FAIL) at ([0-9a-f]{40})(?: \(plan \+ code\))?")
HELPER_FACT_PLAN_RES = (re.compile(r"plan review: (?:PASS|FAIL) at Plan v[0-9]+ \(base [0-9a-f]{7,40}\)"),
                        re.compile(r"opus plan review: (?:PASS|FAIL) sha256 ([0-9a-f]{64})"))


def _helper_fact_of(step, first, hand):
    """The fact's own fields for this stop ({verdict, verdict_sha, plan_sha256}), or None when the line is not one."""
    if step == "build":
        line = first if hand is not None else ""
        return {"verdict": _clean(line, 10 ** 9)[:200], "verdict_sha": None, "plan_sha256": None} if line else None
    if step == "review":
        m = HELPER_FACT_REVIEW_RE.fullmatch(first)
        return {"verdict": first[:200], "verdict_sha": m.group(1), "plan_sha256": None} if m else None
    a, b = HELPER_FACT_PLAN_RES[0].fullmatch(first), HELPER_FACT_PLAN_RES[1].fullmatch(first)
    return {"verdict": first[:200], "verdict_sha": None, "plan_sha256": b.group(1) if b else None} if a or b else None


def _helper_fact_send(agent, key, fact, started, say):
    """Clear the step, write the record ahead, post the fact. "done" (posted or already recorded), "dropped" (clear said no, or
    refused: told, never retried), "kept" (clear held, post did not: the record is kept for the replay, same code) or "pending"
    (the clear itself did not answer: retry later)."""
    sid = f"{fact['card']}/{fact['step']}/{fact['run_id']}"  # XLI-1217 (H1): one log line per attempt; no code, sha, or text
    try:
        got = api_json("POST", STEPCMD_CLEAR_PATH, key, timeout=HELD_TIMEOUT,
                       body={"workbook_id": agent["workbook_id"], "job": fact["card"], "step": fact["step"]})
    except ApiError as e:
        if e.status >= 500 or e.body.get("error") == "not_json":
            _helper_log(sid, None, e.status, "pending")
            return "pending"
        why = _stepcmd_scrub(e.body.get("reason") or e.body.get("message") or e.body.get("error") or f"HTTP {e.status}")[:300]
        say("datastash: " + fact["step"] + " fact not recorded: " + why)
        _helper_log(sid, None, e.status, "dropped", why)
        return "dropped"
    except (OSError, httpclient.HTTPException):
        _helper_log(sid, None, None, "pending")
        return "pending"
    code = got.get("code") if isinstance(got, dict) else None
    if not (isinstance(got, dict) and got.get("cleared") is True and isinstance(code, str) and re.fullmatch(r"[0-9a-f]{32}", code)):
        why = (got.get("reason") or got.get("message") or got.get("error")) if isinstance(got, dict) else None
        say("datastash: " + fact["step"] + " fact not recorded: " + (_stepcmd_scrub(why)[:300] if why else "dds answered no"))
        _helper_log(sid, None, 200, "dropped", _stepcmd_scrub(why)[:300] if why else "")
        return "dropped"
    rec = {"code": code, "cards": got.get("cards"), "step": got.get("step"), "repo": got.get("repo"), "pr": got.get("pr"),
           "sha": got.get("sha"), "expires": got.get("expires"), "helper": True, "run_id": fact["run_id"],
           "verdict": fact["verdict"], "verdict_sha": fact["verdict_sha"], "plan_sha256": fact["plan_sha256"],
           "started": started or _stepcmd_now(), "ended": _stepcmd_now()}
    path = os.path.join(STATE, f"{STEPCMD_RECORD}{hashlib.sha256(code.encode()).hexdigest()[:16]}.json")
    _stepcmd_write(path, rec)
    row, _c = _stepcmd_replay_row(rec)
    kind, text = _stepcmd_post_ex(agent, key, row, code)
    if kind in ("ok", "dropped"):
        _drop(path)
        _helper_log(sid, None, 200, "posted")
        return "done"
    if kind == "no":
        _helper_log(sid, None, 200, "refused", text)
    else:
        _helper_log(sid, None, None, "kept")
    say("datastash: " + fact["step"] + " fact not recorded yet (" + text + "); it is kept.")
    return "kept"


def _helper_note_settle(path, note, agent, key, say):
    """Send the fact a note holds as "post pending"; the note keeps it only while the clear does not answer."""
    state = _helper_fact_send(agent, key, note["fact"], note.get("started"), say)
    if state != "pending":
        write_private(path, json.dumps({k: v for k, v in note.items() if k not in ("post", "fact")}))
    return state


def _helper_pending_retry(agent, key, say):
    """`dds step` and its replay: every note left "post pending" asks clear again and posts."""
    try:
        names = sorted(n for n in os.listdir(STATE) if n.startswith(HELPER_PEND))
    except OSError:
        return
    for n in names:
        path = os.path.join(STATE, n)
        note = read_json(path, {})
        if isinstance(note, dict) and note.get("post") == "post pending" and isinstance(note.get("fact"), dict):
            _helper_note_settle(path, note, agent, key, say)


def helper_finish(inp):
    """SubagentStop (XLI-1139b): the helper's step row gets ended, head (a 40-hex sha in the last message's first line)
    and result (that line when it is a review verdict form, else "other"). Never a block: a rule refusal is told to the
    parent at its next tool call. Raises on what it can't tell (the hook goes on; the note stays for a later stop)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "SubagentStop":
        return
    if not _helper_kept(inp) or not dogfood_on(HELPER_FEATURE):
        return
    prompt = _helper_prompt(inp.get("agent_transcript_path"))
    _helper_sweep()
    pre = HELPER_PEND + hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:32]
    mine = sorted((os.path.getmtime(os.path.join(STATE, n)), n) for n in os.listdir(STATE) if prompt and n.startswith(pre))
    agent, key = _helper_agent(inp) if mine else (None, None)
    if agent is None:
        _helper_log(None, None, None, "early-return", "helper no note or no agent")
        return
    hand = _helper_handback(inp.get("agent_transcript_path"))
    first = _first_line(hand if hand is not None else inp.get("last_assistant_message")).strip("` \t\r\n")  # XLI-1217 U1: code marks
    verdict = bool(HELPER_VERDICT_RE.match(first))
    tp = hashlib.sha256(str(inp.get("agent_transcript_path")).encode("utf-8", "replace")).hexdigest()[:16]
    notes = {n: read_json(os.path.join(STATE, n), {}) for _, n in mine}  # the helper's own transcript finds its own note
    own, free = [n for n in notes if notes[n].get("tp") == tp], [n for n in notes if not notes[n].get("tp")]
    pick = [n for n in own if not notes[n].get("verdict")] or (free if verdict else []) or own or free
    if not pick:  # every note belongs to another transcript
        _helper_log(None, None, None, "early-return", "helper other-transcript")
        return
    note, kept = os.path.join(STATE, pick[0]), notes[pick[0]]
    sid_, tid = kept.get("step_id"), kept.get("helper")
    result, saved = _clean(first, 200) if verdict else "other", kept.get("verdict") or ""
    row = {"step_id": sid_, "ended": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "result": result}
    head = HELPER_HEAD_RE.search(first)
    if head:
        row["head"] = head.group(0)
    try:  # XLI-1172a: the folder's own git says the branch (and the head, when the verdict gave none); 2 s at most
        ghead, branch = _helper_git(inp.get("agent_transcript_path"))
        row.update({k: v for k, v in (("head", None if head else ghead), ("branch", branch)) if v})
    except Exception:  # noqa: BLE001
        pass
    fact = None
    parts_ = sid_.split("/", 2) if isinstance(sid_, str) else []
    if len(parts_) == 3 and parts_[1] in HELPER_FACT_STEPS and isinstance(tid, str):  # XLI-1210: the helper's own end
        got_ = _helper_fact_of(parts_[1], first, hand)
        fact = {"card": parts_[0], "step": parts_[1], "run_id": tid, **got_} if got_ else None
        if fact and parts_[1] == "build" and kept.get("post") == "post pending":
            fact = None  # a build's pending fact is retried as it was; only a review's exact line replaces one (the newest counts)
    keep = {"post": "post pending", "fact": fact} if fact else {}
    # XLI-1210 (H1): the write-ahead note ("post pending" + the fact) goes down before any dds call; the verdict is saved
    # only once the step row has ended (a failed write leaves it unsaved, so a later stop ends the row again)
    write_private(note, json.dumps({**kept, "tp": tp, **keep}))
    res, posted, status, outcome, why = {}, True, None, "skipped", ""
    if isinstance(sid_, str) and not (saved and (not verdict or saved == result)):  # a saved verdict is never undone
        try:
            res = _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id", row)
            status, outcome = 200, str(res.get("outcome") or "none")
            if res.get("outcome") == "refused":  # XLI-1217 U2: a refused end is not posted; the verdict stays unsaved for the next stop
                posted, why = False, res.get("reason")
        except ApiError as e:  # a step tab that refuses the write (403, 404) never costs the sizes
            posted, status, outcome = e.status in (403, 404), e.status, "error"
        except Exception:  # noqa: BLE001  XLI-1210 (H1): dds down (network, timeout, 5xx) never costs the kept fact
            posted, outcome = False, "down"
    _helper_log(sid_, row.get("branch"), status, outcome, why)
    if posted:
        write_private(note, json.dumps({**kept, "tp": tp, "verdict": result if verdict else saved, **keep}))
    try:  # a failed fact never changes the stop (the note keeps it pending)
        sid_now = this_session(inp)["sid"]
        pend = read_json(note, {})
        if pend.get("post") == "post pending" and isinstance(pend.get("fact"), dict):
            _helper_note_settle(note, pend, agent, key, lambda t: add_outcome(sid_now, t) if sid_now else None)
    except Exception:  # noqa: BLE001
        pass
    reason = res.get("reason") if res.get("outcome") == "refused" else None
    if isinstance(reason, str) and reason.startswith("rule_broken") and this_session(inp)["sid"]:
        add_outcome(this_session(inp)["sid"], "datastash: " + _clean(reason, 500))
    if isinstance(tid, str):
        try:  # XLI-1217 (H1): the Helper runs write is logged too, and a dds that is down never raises out of the hook
            ran = _helper_post(agent, key, HELPER_TAB, "helper", {"helper": tid, **_helper_reads(inp.get("agent_transcript_path"))})
            if ran.get("outcome") == "refused":
                _helper_log(sid_, None, 200, "refused", ran.get("reason"))
            else:
                _helper_log(sid_, None, 200, "posted")
        except ApiError as e:
            b = e.body if isinstance(e.body, dict) else {}
            if e.status in (403, 404) or 400 <= e.status < 500:
                _helper_log(sid_, None, e.status, "refused", b.get("reason") or b.get("error") or "")
            else:
                _helper_log(sid_, None, e.status, "unreachable")
        except Exception:  # noqa: BLE001
            _helper_log(sid_, None, None, "unreachable")
    if verdict and head and isinstance(sid_, str):  # XLI-1172a: the reviewed diff's hash, found in the background
        repos = [r for s_, _p, r in _cmd_steps(project_of(inp)) if s_ == "merge" and r]
        if repos:
            _step_spawn(inp, {"kind": "review", "step_id": sid_, "repo": repos[0], "head": head.group(0)})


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
    deny = note = sid_ = runs = None
    flagged = []
    known = step in HELPER_STEPS or (bool(m) and card is not None and step in _mot_steps(agent, key))  # XLI-1172e: Motions' words
    if m and (card is None or not known):
        deny = HELPER_STEP_LINE
    elif m:
        tab = os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT
        try:
            res = _helper_post(agent, key, tab, "step_id", {"step_id": f"{card}/{step}/{tid}", "card": card, "step": step,
                                                            "started": now, "note": f"helper {tid}"}, flagged)
            if res.get("outcome") != "refused":
                sid_ = f"{card}/{step}/{tid}"
                stop, rnote, rid = rules_judge(inp, agent, key, tid, card, sid_, flagged, "Not started.")  # XLI-1167
                note = rnote or note
                if stop:  # a hardened rule's flag on this save: the row ends here, no open row is left
                    deny = stop
                    try:
                        _helper_post(agent, key, tab, "step_id", {"step_id": sid_, "ended": now, "result": "blocked " + rid})
                    except Exception:  # noqa: BLE001  the block stands
                        pass
                else:
                    _helper_pend(prompt, tid, sid_, sid=this_session(inp)["sid"])
                    if step == "check-first":  # XLI-1490: the card's title goes on this row from the background run
                        _step_spawn(inp, {"kind": "title", "step_id": sid_, "card": card})
        except ApiError as e:
            if e.status not in (403, 404):
                raise
            res, note = {}, _told_once(inp, "helper-tab-told", HELPER_TAB_NOTE)
        reason = res.get("reason") if res.get("outcome") == "refused" else None
        if isinstance(reason, str) and reason.startswith("rule_broken"):
            deny = "datastash: " + _clean(reason, 500)
    try:  # a failed record never changes the answer (a refusal stands; anything else lets the helper start)
        runs = _helper_post(agent, key, HELPER_TAB, "helper", {
            "helper": tid, "card": card or "", "step": step if known else "",
            "role": _clean(ti.get("subagent_type"), 64) or "", "model": _clean(ti.get("model"), 64) or "inherit",
            "brief_sha256": hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest(), "started": now,
            "gate": "refused" if deny else "started", "brief_role": _helper_role(prompt)})
        runs = runs.get("outcome") == "refused"
        if not deny:
            _helper_pend(prompt, tid, sid_, tid, this_session(inp)["sid"], now)
    except ApiError as e:  # XLI-1166: a Helper runs tab that refuses the write is told to the AI once (never a block)
        runs = e.status in (403, 404)
    except Exception:  # noqa: BLE001
        pass
    if runs is True:
        note = " ".join(x for x in (note, _told_once(inp, "helper-runs-told", HELPER_RUNS_NOTE)) if x) or None
    if not deny and not m and fill_is_on(agent, key):  # XLI-1280 P: PT can't count this helper's lane (never a block)
        note = " ".join(x for x in (note, HELPER_NO_LINE) if x)
    if deny:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": deny}}
    return note


# XLI-1280 card P (the lane fill): a running helper's Card steps row says `seen` (at most every 10 minutes, so PT frees a
# dead helper's lane in 30), a helper the jobs board marks died ends its row as died, and a spawn with no dds-step line is
# told (once per spawn, never a block) that PT can't count its lane. Only step_id, seen, ended and result leave.
HELPER_BEAT_SECONDS = 600
HELPER_BEAT_CAP = 3  # died rows sent at one session start (the hook has 10 s)
FILL_FACTS, FILL_KEY, FILL_CACHE = "Job facts", "switch / driver / fill / ", "fill-on-cache"
HELPER_NO_LINE = ("datastash: this helper has no dds-step line, so PT can't count its lane. A resumed helper holds a lane "
                  "PT reads as free too: while lane fill is on, spawn a fresh helper with a dds-step line; do not resume one.")


def _helper_notes(path):
    """{note path: note} of the helper-pend notes for the brief that opens this subagent transcript."""
    prompt = _helper_prompt(path)
    pre = HELPER_PEND + hashlib.sha256(prompt.encode("utf-8", "replace")).hexdigest()[:32]
    return {os.path.join(STATE, n): read_json(os.path.join(STATE, n), {}) for n in sorted(os.listdir(STATE))
            if prompt and n.startswith(pre)}


def helper_beat(inp):
    """PostToolUse inside a subagent: bind it to its helper-pend note (its transcript path's hash, kept as "bound"; "tp" is
    the stop's own) and, at most every 10 minutes, upsert {step_id, seen}. Raises on what it can't tell (the caller goes on)."""
    aid = inp.get("agent_id")
    if not isinstance(aid, str) or not _helper_kept(inp):
        return
    path, now = _jobs_sub_paths(inp, aid)[0], time.time()
    bound, notes = hashlib.sha256(path.encode("utf-8", "replace")).hexdigest()[:16], _helper_notes(path)
    free = sorted((p for p, n in notes.items() if not n.get("bound") and not n.get("tp")), key=os.path.getmtime)
    pick = [p for p, n in notes.items() if n.get("bound") == bound] or free[:1]
    if not pick or not isinstance(notes[pick[0]].get("step_id"), str) or now - float(notes[pick[0]].get("beat") or 0) < HELPER_BEAT_SECONDS:
        return
    if not dogfood_on(HELPER_FEATURE):  # the flag ask (a network call) only when a beat is due
        return
    agent, key = _helper_agent(inp)
    if agent is not None:  # the beat time is kept first: a dds that is down is asked again in 10 minutes, not at every call
        write_private(pick[0], json.dumps({**notes[pick[0]], "bound": bound, "beat": now}))
        _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id",
                     {"step_id": notes[pick[0]]["step_id"], "seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))})


def helper_died(inp, died):
    """SessionStart: each subagent the jobs board marked died ends its Card steps row as died (once; a stop that ended it
    first leaves a verdict or no bound note, so nothing is sent). Never raises."""
    try:
        notes = {os.path.join(STATE, n): read_json(os.path.join(STATE, n), {}) for n in os.listdir(STATE) if n.startswith(HELPER_PEND)}
        if not died or not any(n.get("bound") for n in notes.values()) or not _helper_kept(inp):
            return  # a note exists only where the process-steps flag was on; nothing local to end means no call and no flag ask
        agent, key = _helper_agent(inp)
        if agent is None:
            return
        sent = 0
        for rec in died:
            bound = hashlib.sha256(str(rec.get("local_path") or "").encode("utf-8", "replace")).hexdigest()[:16]
            for p, n in notes.items():
                if sent < HELPER_BEAT_CAP and rec.get("local_path") and n.get("bound") == bound and not n.get("died") \
                        and not n.get("tp") and not n.get("verdict") and isinstance(n.get("step_id"), str):
                    _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id",
                                 {"step_id": n["step_id"], "ended": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "result": "died"})
                    write_private(p, json.dumps({**n, "died": True}))
                    sent += 1
    except Exception:  # noqa: BLE001  fails open: the next session start asks again
        pass


def fill_is_on(agent, key):
    """True when the newest "switch / driver / fill / <repo>" row of the workbook's Job facts says on (the answer is kept
    10 minutes; a read that fails is False and not kept)."""
    p = os.path.join(STATE, FILL_CACHE)
    kept = read_json(p, None) if os.path.exists(p) else None
    if isinstance(kept, dict) and kept.get("wb") == agent["workbook_id"] and time.time() - float(kept.get("at") or 0) < HELPER_BEAT_SECONDS:
        return bool(kept.get("on"))
    try:
        on = False
        for r in all_tab_rows(key, agent["workbook_id"], FILL_FACTS, 3, time.time() + 4) or []:
            c = r.get("cells") if isinstance(r, dict) and not r.get("deleted") else None
            if isinstance(c, dict) and str(c.get("key") or "").startswith(FILL_KEY):
                on = c.get("result") == "on"
        ensure_dirs()
        write_private(p, json.dumps({"wb": agent["workbook_id"], "at": time.time(), "on": on}))
        return on
    except Exception:  # noqa: BLE001
        return False
