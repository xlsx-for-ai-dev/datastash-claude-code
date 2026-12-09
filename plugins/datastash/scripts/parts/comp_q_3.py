def _waits_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v >= 0


def ab_windows(s):
    v = read_json(AB_PATH, {})
    w = (v.get("agents") or {}).get(s) if isinstance(v.get("agents"), dict) else None
    return [x for x in w if isinstance(x, dict) and _waits_num(x.get("from")) and _waits_num(x.get("until"))] \
        if isinstance(w, list) else []


def ab_off(s, at=None):
    """True while the person's typed A/B switch has DDS wake-ups off for agent s (at: that time; default now)."""
    at = time.time() if at is None else at
    return any(w["from"] <= at < w["until"] for w in ab_windows(s))


def ab_off_until(s, at=None):
    """The end of the off window agent s is in at that time (default now), or None while DDS is on."""
    at = time.time() if at is None else at
    live = [w["until"] for w in ab_windows(s) if w["from"] <= at < w["until"]]
    return max(live) if live else None


def ab_mode(s, at):
    return "off" if ab_off(s, at) else "on"


def _ab_set(s, on, now=None):
    """The switch for agent s: off for AB_LENGTH from now, or on now (an open window ends now). Answers (changed, until)."""
    now = time.time() if now is None else now
    ensure_dirs()
    lock = open(AB_PATH + ".lock", "a")
    try:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        v = read_json(AB_PATH, {})
        agents = v.get("agents") if isinstance(v.get("agents"), dict) else {}
        wins = [x for x in agents.get(s) or [] if isinstance(x, dict) and _waits_num(x.get("from"))
                and _waits_num(x.get("until"))]
        live = [x for x in wins if x["from"] <= now < x["until"]]
        if not on:
            if live:
                return False, live[-1]["until"]
            wins.append({"from": now, "until": now + AB_LENGTH, "by": "typed"})
            until = now + AB_LENGTH
        else:
            if not live:
                return False, None
            for x in live:
                x["until"] = now
            until = None
        agents[s] = wins[-50:]
        write_private(AB_PATH, json.dumps({"agents": agents}))
        return True, until
    finally:
        lock.close()


def _waits_row(s, label, start, end, rid=None):
    """One finished wait, or None (not a wait: under a second, or an end before its start)."""
    if not (_waits_num(start) and _waits_num(end)) or end - start < WAITS_MIN_SECONDS or label not in WAITS_LABELS:
        return None
    rid = rid or f"{label}-{int(start * 1000)}-{secrets.token_hex(3)}"
    return {"key": rid, "label": label, "start": round(start, 3), "end": round(end, 3),
            "seconds": int(round(end - start)), "dds": ab_mode(s, start)}


def _waits_add(st, s, label, start, end, rid=None):
    r = _waits_row(s, label, start, end, rid)
    if r is None:
        return False
    st["new"].append(r)
    return True


def _waits_close_subs(st, s, now):
    """A background subagent that stopped: its result is read at the main session's next step (now)."""
    changed = False
    for k, v in list(st["open"]["sub"].items()):
        if isinstance(v, dict) and _waits_num(v.get("stopped")) and v["stopped"] <= now:
            _waits_add(st, s, "subagent", v.get("at"), now)
            del st["open"]["sub"][k]
            changed = True
    return changed


def _waits_agent(inp):
    """The slug of this hook's session's own agent, or None (no agent here, the person's main session, a folder left off,
    or a subagent's own hook). Looked up once per session (a miss again after WAITS_SID_RECHECK)."""
    sid = inp.get("session_id") if isinstance(inp, dict) else None
    if not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return None
    if sid in _WAITS_SAW:
        return _WAITS_SAW[sid]
    path = os.path.join(STATE, f"waits-sid-{sid}.json")
    v = read_json(path, {})
    if isinstance(v.get("slug"), str) and os.path.exists(conf_path(v["slug"])):
        _WAITS_SAW[sid] = v["slug"]
        return v["slug"]
    if _waits_num(v.get("none_at")) and time.time() - v["none_at"] < WAITS_SID_RECHECK:
        return None
    s = None
    try:
        if not off_here(inp) and not is_main_session(this_session(inp)):
            a = _own_agent(inp)
            s = a["slug"] if a is not None else None
    except Exception:  # noqa: BLE001  can't tell: nothing recorded
        s = None
    try:
        ensure_dirs()
        write_private(path, json.dumps({"slug": s} if s else {"none_at": time.time()}))
    except OSError:
        pass
    _WAITS_SAW[sid] = s
    return s


def _person_prompt(inp):
    p = inp.get("prompt")
    return isinstance(p, str) and not p.lstrip().startswith(("<task-notification", "<system-reminder"))


def waits_hook(inp, now=None):
    """Every hook the plugin runs calls this first (PreToolUse, PostToolUse, PostToolUseFailure, UserPromptSubmit, Stop,
    SubagentStop): the waits this step opens or ends, for this session's own agent. Never fails a hook."""
    try:
        return _waits_hook(inp, time.time() if now is None else now)
    except Exception as e:  # noqa: BLE001
        try:
            log("status", f"waits: {type(e).__name__}")
        except Exception:  # noqa: BLE001
            pass
        return None


def _waits_hook(inp, now):
    if not isinstance(inp, dict):
        return None
    ev = inp.get("hook_event_name")
    sub_stop = ev == "SubagentStop"
    if inp.get("agent_id") and not sub_stop:
        return None  # a subagent's own tool calls: not the agent's waits
    if ev not in ("PreToolUse", "PostToolUse", "PostToolUseFailure", "UserPromptSubmit", "Stop", "SubagentStop",
                  "SessionEnd", "SessionStart"):
        return None
    if ev == "SessionStart" and inp.get("source") != "resume":
        return None  # a resumed session: what it left open (no SessionEnd, a crash) closes at its last activity
    if ev in ("PostToolUse", "PostToolUseFailure") and inp.get("tool_name") not in ("Agent", "Task"):
        return None  # nothing to end: no file is read
    s = _waits_agent(inp)
    if s is None:
        return None
    sid = inp["session_id"]
    tool = inp.get("tool_name")
    tid = inp.get("tool_use_id") if isinstance(inp.get("tool_use_id"), str) else None

    def fn(st):
        o, changed = st["open"], False
        if ev in ("SessionEnd", "SessionStart"):
            return _waits_end_session(st, s, sid)
        if ev != "PreToolUse" or now - (o["act"].get(sid) or 0) >= WAITS_ACT_EVERY:
            o["act"][sid] = now  # the session's last activity: where a wait it leaves open at its end closes
            if len(o["act"]) > 50:
                o["act"] = dict(sorted(o["act"].items(), key=lambda kv: kv[1] or 0)[-50:])
            changed = True
        if ev in ("PreToolUse", "UserPromptSubmit"):
            if _waits_num(o.get("notice")) and o["notice"] <= now:
                other = o.get("notice_sid")
                if other and other != sid:
                    # the notice came to another session that ended with no SessionEnd (a crash, a kill): it closes at
                    # that session's last activity, never at this later step
                    end = o["act"].get(other)
                    if _waits_num(end):
                        _waits_add(st, s, "notice", o["notice"], min(end, now))
                else:
                    _waits_add(st, s, "notice", o["notice"], now)
                o["notice"], o["notice_sid"] = None, None
                changed = True
            changed = _waits_close_subs(st, s, now) or changed
            if sid in o["idle"]:
                if ev == "UserPromptSubmit" and _person_prompt(inp):
                    _waits_add(st, s, "idle", o["idle"][sid], now)
                del o["idle"][sid]  # a tool call first: the agent woke by itself, not by the person
                changed = True
            if ev == "PreToolUse" and tool in ("Agent", "Task") and tid:
                o["sub"][tid] = {"at": now, "sid": sid}
                changed = True
        elif ev in ("PostToolUse", "PostToolUseFailure") and tool in ("Agent", "Task") and tid in o["sub"]:
            r = inp.get("tool_response")
            if ev == "PostToolUse" and isinstance(r, dict) and (r.get("isAsync") is True or r.get("status") == "async_launched"):
                o["sub"][tid]["agent"] = str(r.get("agentId") or "")[:64] or None  # runs on: read once it stops
            else:
                if ev == "PostToolUse":
                    _waits_add(st, s, "subagent", o["sub"][tid].get("at"), now)  # a foreground result, read now
                del o["sub"][tid]
            changed = True
        elif ev == "Stop":
            changed = _waits_close_subs(st, s, now)
            o["idle"][sid] = now  # the latest turn end starts the wait for the person
            changed = True
        elif sub_stop:
            aid = str(inp.get("agent_id") or "")
            for v in o["sub"].values():
                if isinstance(v, dict) and v.get("agent") and v["agent"] == aid and not v.get("stopped"):
                    v["stopped"] = now
                    changed = True
        return changed

    return _waits_update(s, fn)


def _waits_end_session(st, s, sid):
    """The session sid ended (or was resumed after it ended with no SessionEnd): every wait it left open closes at its
    last activity, never later (no time with no agent running is recorded); one that starts after it is dropped."""
    o = st["open"]
    last = o["act"].pop(sid, None)
    changed = last is not None
    if sid in o["idle"]:
        if _waits_num(last):
            _waits_add(st, s, "idle", o["idle"][sid], last)
        del o["idle"][sid]
        changed = True
    if _waits_num(o.get("notice")) and o.get("notice_sid") in (sid, None):
        if _waits_num(last):
            _waits_add(st, s, "notice", o["notice"], last)
        o["notice"], o["notice_sid"] = None, None
        changed = True
    for k, v in list(o["sub"].items()):
        if isinstance(v, dict) and v.get("sid") == sid:
            if _waits_num(last):
                _waits_add(st, s, "subagent", v.get("at"), last)
            del o["sub"][k]
            changed = True
    return changed


def waits_session_gone(s, sid):
    """The listener saw its session's process end: the waits that session left open close at its last activity."""
    if not isinstance(sid, str) or not sid:
        return None
    try:
        return _waits_update(s, lambda st: _waits_end_session(st, s, sid))
    except Exception as e:  # noqa: BLE001  never in the listener's way
        log(s, f"waits: session end {type(e).__name__}")
        return None


def waits_notice(s, now=None, sid=None):
    """The listener saw a new inbox item for agent s: a notice wait starts now, unless one is already waiting. sid: the
    session the listener wakes (a wait it leaves open closes at that session's end)."""
    now = time.time() if now is None else now

    def fn(st):
        if _waits_num(st["open"].get("notice")):
            return False
        st["open"]["notice"] = now
        st["open"]["notice_sid"] = sid if isinstance(sid, str) and sid else None
        return True

    try:
        return _waits_update(s, fn)
    except Exception as e:  # noqa: BLE001  never in the listener's way
        log(s, f"waits: notice {type(e).__name__}")
        return None


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _union_seconds(spans):
    total, cur = 0.0, None
    for a, b in sorted(spans):
        if cur is None or a > cur[1]:
            if cur is not None:
                total += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    return total + (cur[1] - cur[0] if cur is not None else 0.0)


def _waits_day(t):
    return time.strftime("%Y-%m-%d", time.gmtime(t))


def waits_by_day(rows):
    """{day: {"on": seconds, "off": seconds, "all": seconds}}: the measured waiting of each UTC day, overlaps counted once
    (a wait that runs past midnight counts in each day it covers), split by whether DDS was on or off when the wait began;
    "all" is the day's waiting with every overlap counted once (an on wait overlapping an off one too)."""
    spans = {}
    for r in rows:
        if not isinstance(r, dict) or not (_waits_num(r.get("start")) and _waits_num(r.get("end"))):
            continue
        a, b, mode = r["start"], r["end"], "off" if r.get("dds") == "off" else "on"
        while a < b:
            day = _waits_day(a)
            nxt = (int(a // 86400) + 1) * 86400.0
            spans.setdefault(day, {}).setdefault(mode, []).append((a, min(b, nxt)))
            a = nxt
    return {d: dict({m: _union_seconds(v.get(m, [])) for m in ("on", "off")},
                    all=_union_seconds(v.get("on", []) + v.get("off", []))) for d, v in spans.items()}


def _waited_in(rows, a, b):
    return _union_seconds([(max(r["start"], a), min(r["end"], b)) for r in rows
                           if isinstance(r, dict) and _waits_num(r.get("start")) and _waits_num(r.get("end"))
                           and r["end"] > a and r["start"] < b])


def ab_results(s, rows, since, now=None):
    """The measured A/B for agent s: one entry per off window that has ended: its waiting, and the waiting in the same
    length of time right before it (DDS on), or why there is no comparison."""
    now = time.time() if now is None else now
    out = []
    for w in ab_windows(s):
        a, b = w["from"], min(w["until"], now)
        if b <= a:
            continue
        if w["until"] > now:
            out.append({"from": a, "until": w["until"], "open": True})
            continue
        n = b - a
        if not _waits_num(since) or since > a - n:
            out.append({"from": a, "until": b, "short": True})
            continue
        off, on = _waited_in(rows, a, b), _waited_in(rows, a - n, a)
        out.append({"from": a, "until": b, "off": off, "on": on, "saved": off - on})
    return out


def _hours(sec):
    h = sec / 3600.0
    if h < 0.05 and sec > 0:
        return f"{max(1, int(round(sec / 60)))} min"
    return f"{h:.1f}".rstrip("0").rstrip(".") + " h"


def _md(t):
    return time.strftime("%b %d", time.gmtime(t)).replace(" 0", " ")


def _mdh(t):
    return time.strftime("%b %d %H:%M UTC", time.gmtime(t)).replace(" 0", " ", 1)
