def _jobs_iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if _jobs_num(t) else ""


def _jobs_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def _jobs_text(v, n=200):
    t = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", v if isinstance(v, str) else "")).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _jobs_say(v):
    """Review M5: model-written words (a description, the to-do in progress) with every email, phone number and
    key-shaped word removed, at most JOBS_SAY_MAX characters."""
    t = _jobs_text(v, 4000)
    for r in (JOBS_EMAIL_RE, JOBS_KEYISH_RE, JOBS_PHONE_RE):
        t = r.sub(JOBS_GONE, t)
    return _jobs_text(t, JOBS_SAY_MAX)


def _jobs_q(v, n=JOBS_SAY_MAX):
    """Review L3: a job value for the session start's words: quoted and escaped (it can never close its quotes)."""
    return json.dumps(_jobs_text(v, n), ensure_ascii=False)


def _jobs_file_ok(p):
    """A regular file of this user (a transcript or an output file), as its real path, or ""."""
    try:
        if not isinstance(p, str) or not p or "\x00" in p:
            return ""
        s = os.lstat(p)
        return os.path.realpath(p) if stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() else ""
    except (OSError, ValueError):
        return ""


def _jobs_who(inp):
    """(agent, folder) for this hook's session when its folder's own agent keeps jobs (on this computer), else None.
    XLI-615: with no keyed agent, this folder's agent on the computer's sign-in (its own slug and jobs file)."""
    if not isinstance(inp, dict) or off_here(inp):
        return None
    agent = _own_agent(inp)
    if agent is None and identity(inp=inp, lookup=True) is not None:  # XLI-963: no folder agent where C2 would refuse
        agent = folder_agent_here(project_of(inp), this_session(inp))
    if agent is None or not JOBS_SLUG_RE.fullmatch(str(agent.get("slug") or "")):
        return None
    return agent, os.path.realpath(project_of(inp))


def _jobs_proc():
    pid = _session_pid()
    return pid, _proc_start(pid)


def _jobs_change(agent, fn):
    """fn(jobs) changes jobs and answers the ids it changed; the file is written on this computer only."""
    return _jobs_update(agent["slug"], lambda st: bool([j for j in (fn(st["jobs"]) or []) if j in st["jobs"]]))


def _jobs_net_off():
    return os.environ.get("DATASTASH_NO_NETWORK") == "1"


def _jobs_new(jid, kind, what, card, inp, now, transcript=""):
    pid, pstart = _jobs_proc()
    return {"id": jid, "kind": kind, "what": what, "card": card or "", "computer": _device_name(),
            "session": str(inp.get("session_id") or ""), "started": now, "last_seen": now, "last_step": "",
            "transcript": transcript, "outcome": "running", "pid": pid, "pstart": pstart}


def _jobs_sub_paths(inp, aid):
    """The subagent's own transcript and meta file in this session's folder (Claude Code's layout), or ("", {})."""
    tp, sid = inp.get("transcript_path"), inp.get("session_id")
    if not isinstance(tp, str) or not tp or not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return "", {}
    p = os.path.join(os.path.dirname(tp), sid, "subagents", f"agent-{aid}.jsonl")
    return p, read_json(p[: -len(".jsonl")] + ".meta.json", {})


def _jobs_step(name, ti):
    """A tool call as a short step: a command's description, the file an edit touched, the todo in progress."""
    ti = ti if isinstance(ti, dict) else {}
    name = name if isinstance(name, str) else ""
    if name == "Bash":
        return _jobs_say(ti.get("description")) or "a shell command"
    if name == "TodoWrite":
        doing = [t.get("content") for t in ti.get("todos") or [] if isinstance(t, dict) and t.get("status") == "in_progress"]
        return _jobs_say(doing[0] if doing else "") or "updated its todo list"
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit", "Read"):
        f = ti.get("file_path") or ti.get("notebook_path")
        return _jobs_say(f"{name} {os.path.basename(f)}" if isinstance(f, str) and f else name)
    if name in ("Agent", "Task"):
        return _jobs_say(f"{name}: {ti.get('description') or ''}".rstrip(": "))
    return _jobs_say(name)


def _jobs_last_step_of(path):
    """The last tool call in a subagent's transcript, as a step, or ""."""
    p = _jobs_file_ok(path)
    if not p:
        return ""
    try:
        with open(p, "rb") as f:
            f.seek(max(0, os.path.getsize(p) - JOBS_STEP_TAIL))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        msg = e.get("message") if isinstance(e, dict) else None
        if not isinstance(msg, dict) or msg.get("role") != "assistant" or not isinstance(msg.get("content"), list):
            continue
        uses = [c for c in msg["content"] if isinstance(c, dict) and c.get("type") == "tool_use"]
        if uses:
            return _jobs_step(uses[-1].get("name"), uses[-1].get("input"))
    return ""


def _jobs_sub_start(agent, folder, inp, now):
    aid = inp.get("agent_id")
    if not isinstance(aid, str) or not JOBS_ID_RE.fullmatch(aid):
        return
    path, meta = _jobs_sub_paths(inp, aid)
    what = _jobs_say(meta.get("description")) or _jobs_say(inp.get("agent_type")) or "subagent"
    card = tpc_card(what) or card_of_session(folder)
    rec = _jobs_new("sub:" + aid, "subagent", what, card, inp, now, path)

    def fn(jobs):
        if "sub:" + aid in jobs:
            return []
        jobs["sub:" + aid] = rec
        return ["sub:" + aid]
    _jobs_change(agent, fn)


def _jobs_sub_stop(agent, folder, inp, now):
    aid = inp.get("agent_id")
    if not isinstance(aid, str) or not JOBS_ID_RE.fullmatch(aid):
        return
    path = inp.get("agent_transcript_path")
    step = _jobs_last_step_of(path)

    def fn(jobs):
        rec = jobs.get("sub:" + aid)
        if rec is None:  # its start was not seen (an older plugin, a hook that did not run): the stop still counts
            p, meta = _jobs_sub_paths(inp, aid)
            what = _jobs_say(meta.get("description")) or _jobs_say(inp.get("agent_type")) or "subagent"
            rec = jobs["sub:" + aid] = _jobs_new("sub:" + aid, "subagent", what, tpc_card(what) or card_of_session(folder),
                                                 inp, now, _jobs_file_ok(path) or p)
        elif _jobs_num(rec.get("ended")):
            return []
        rec.update(ended=now, last_seen=now, outcome="finished")
        if step:
            rec["last_step"] = step
        return [rec["id"]]
    _jobs_change(agent, fn)


def _jobs_in_flight(agent, folder, inp, now):
    """A turn end (Stop, SubagentStop): Claude Code's in-flight list. A shell job of this session that is no longer in it
    finished; one in it that is not known yet is added; each one in it was seen now (at most once a minute)."""
    tasks = inp.get("background_tasks")
    sid = str(inp.get("session_id") or "")
    if not isinstance(tasks, list) or not sid:
        return
    live = {}
    for t in tasks:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and JOBS_ID_RE.fullmatch(t["id"]):
            live[t["id"]] = t
    me = _device_name()

    def fn(jobs):
        out = []
        for tid, t in live.items():
            kind = "shell" if t.get("type") == "shell" else "subagent" if t.get("type") == "subagent" else None
            if kind is None:
                continue
            jid = ("sh:" if kind == "shell" else "sub:") + tid
            rec = jobs.get(jid)
            if rec is None and kind == "shell":
                d = t.get("description") if t.get("description") != t.get("command") else ""  # never the command text
                what = _jobs_say(d) or "a background command"
                jobs[jid] = _jobs_new(jid, "shell", what, tpc_card(what) or card_of_session(folder), inp, now,
                                      _jobs_out_path(tid, inp))
                out.append(jid)
            elif rec is not None and not _jobs_num(rec.get("ended")) \
                    and now - (rec.get("last_seen") or 0) >= JOBS_SEEN_SECONDS:
                rec["last_seen"] = now
                out.append(jid)
        for jid, rec in jobs.items():
            if isinstance(rec, dict) and rec.get("kind") == "shell" and rec.get("session") == sid \
                    and rec.get("computer") == me and not _jobs_num(rec.get("ended")) and jid[3:] not in live:
                rec.update(ended=now, outcome="finished")
                out.append(jid)
        return out
    _jobs_change(agent, fn)


def _jobs_out_path(tid, inp, resp=None):
    """The background command's output file on this computer, when it is there, else ""."""
    cands = []
    if isinstance(resp, dict):
        cands.append(resp.get("backgroundOutputPath"))
        for k in ("stdout", "stderr"):
            m = JOBS_OUT_RE.search(resp.get(k) or "") if isinstance(resp.get(k), str) else None
            if m:
                cands.append(m.group(1))
    sid = inp.get("session_id")
    if isinstance(sid, str) and re.fullmatch(SID_RE, sid):
        import glob
        cands += sorted(glob.glob(os.path.join(tempfile.gettempdir(), f"claude-{os.getuid()}", "*", glob.escape(sid),
                                               "tasks", glob.escape(tid) + ".output")))
    for c in cands:
        p = _jobs_file_ok(c)
        if p and os.path.basename(p) == tid + ".output":
            return p
    return ""


def jobs_tool_hook(inp):
    """PostToolUse (from _agent_tool): a Bash call now in the background starts a shell job; a tool call inside a
    subagent moves that subagent's last_seen and last step on (at most once a minute). Local only. Never raises, never
    prints."""
    try:
        if not isinstance(inp, dict) or inp.get("hook_event_name") != "PostToolUse":
            return
        resp, aid = inp.get("tool_response"), inp.get("agent_id")
        tid = resp.get("backgroundTaskId") if isinstance(resp, dict) and inp.get("tool_name") == "Bash" else None
        bg = isinstance(tid, str) and JOBS_ID_RE.fullmatch(tid) is not None
        sub = isinstance(aid, str) and JOBS_ID_RE.fullmatch(aid) is not None
        if not bg and not sub:
            return
        stamp = None
        if sub and not bg:  # the cheap check first: one stat per tool call
            stamp = os.path.join(STATE, "jobs-seen-" + hashlib.sha256(aid.encode()).hexdigest()[:16])
            try:
                if time.time() - os.stat(stamp).st_mtime < JOBS_SEEN_SECONDS:
                    return
            except OSError:
                pass
        if stamp:  # XLI-1280 P: the helper's step row says it is alive (its own check keeps it to every 10 minutes)
            ensure_dirs()
            write_private(stamp, "")
            try:
                helper_beat(inp)
            except Exception:  # noqa: BLE001
                pass
        who = _jobs_who(inp)
        if who is None:
            return
        agent, folder = who
        now = time.time()
        if bg:
            ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
            what = _jobs_say(ti.get("description")) or "a background command"
            rec = _jobs_new("sh:" + tid, "shell", what, tpc_card(what) or card_of_session(folder), inp, now,
                            _jobs_out_path(tid, inp, resp))
            if sub:
                rec["last_step"] = _jobs_say(f"started by subagent {aid}")
            _jobs_change(agent, lambda jobs: [] if rec["id"] in jobs else [jobs.setdefault(rec["id"], rec)["id"]])
            return
        ensure_dirs()
        write_private(stamp, "")
        step = _jobs_step(inp.get("tool_name"), inp.get("tool_input"))

        def fn(jobs):
            rec = jobs.get("sub:" + aid)
            if rec is None or _jobs_num(rec.get("ended")):
                return []
            rec.update(last_seen=now, last_step=step)
            if rec.get("what") in ("", "subagent") or rec.get("what") == _jobs_say(inp.get("agent_type")):
                _p, meta = _jobs_sub_paths(inp, aid)  # the description is written once the subagent runs
                rec["what"] = _jobs_say(meta.get("description")) or rec.get("what") or "subagent"
                rec["card"] = rec.get("card") or tpc_card(rec["what"]) or ""
            return [rec["id"]]
        _jobs_change(agent, fn)
    except Exception:  # noqa: BLE001 a hook never fails a session
        pass
