def _agent_tool(inp):
    hook_heartbeat("tool", inp, throttle=TOOL_HEARTBEAT_EVERY)
    step_touch_hook(inp)  # XLI-392 N2: the step heartbeat (background, at most once a minute; never adds a row)
    jobs_tool_hook(inp)  # XLI-397 A: a command moved to the background, a subagent's last step (this computer only)
    try:
        tsid = inp.get("session_id") if isinstance(inp, dict) else None
        turn_used_tool(tsid if isinstance(tsid, str) and re.fullmatch(SID_RE, tsid) else None, inp)
    except Exception:
        pass
    try:
        record, why = tool_carries_datastash(inp)
    except Exception:  # default-deny
        record, why = True, "error"
    if not record:
        return 0
    sid = inp.get("session_id") if isinstance(inp, dict) else None
    sid = sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None
    if sid and not os.path.exists(_main_path(sid)):
        try:
            ensure_dirs()
            write_private(os.path.join(STATE, f"agent-used-sid-{sid}"), json.dumps({"why": why, "at": int(time.time())}))
        except OSError:
            pass
    mark_agent_use(this_session(inp if isinstance(inp, dict) else {}), why)
    return 0


# XLI-508 (S25): a prompt the hook blocked stays in Claude Code's input box, so the person's next line joins onto it
# ("<the earlier line><datastash sync ...>") and the step never starts. The hook keeps only a hash and the length of the
# last prompt it blocked in this session (never its text); a later prompt that starts with exactly that text and ends in
# a step of the person's own (typed_step_phrase) gets one line: what happened and the one line to type. Nothing runs.
JOINED_FRESH = 1800  # a blocked prompt is looked for at the start of the next ones for this long
JOINED_LINE = "Your last line was still in the input box, so this one came in joined to it. Clear the input box, then type **{line}**."


def _blocked_prompt_path(sid):
    return os.path.join(STATE, f"blocked-prompt-{sid}.json")


def _prompt_salt_path():
    return os.path.join(STATE, "blocked-prompt.salt")


def _prompt_salt():
    """This install's own random salt for the blocked-prompt hash (made once, mode 600, never sent)."""
    p = _prompt_salt_path()
    try:
        with open(p, "r") as f:
            v = f.read().strip()
        if re.fullmatch(r"[0-9a-f]{64}", v):
            return bytes.fromhex(v)
    except OSError:
        pass
    ensure_dirs()
    v = secrets.token_hex(32)
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(v + "\n")
    except FileExistsError:  # another hook made it first (or it was not valid): use the one there, else a fresh one
        try:
            with open(p, "r") as f:
                w = f.read().strip()
            if re.fullmatch(r"[0-9a-f]{64}", w):
                return bytes.fromhex(w)
        except OSError:
            pass
        write_private(p, v + "\n")
    return bytes.fromhex(v)


def _prompt_digest(text):
    """An HMAC of the prompt under this install's own salt: the same text gives a different hash on every computer."""
    return hmac.new(_prompt_salt(), text.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def note_blocked_prompt(inp, out):
    """After the prompt hook: when it blocked this prompt, keep its hash and length for this session (mode 600)."""
    sid, p = _sid(inp), inp.get("prompt")
    if not sid or not isinstance(p, str) or not p:
        return
    last = None
    for line in reversed((out or "").strip().splitlines()):
        try:
            last = json.loads(line)
            break
        except ValueError:
            continue
    if isinstance(last, dict) and last.get("decision") == "block":
        ensure_dirs()
        write_private(_blocked_prompt_path(sid), json.dumps({"h": _prompt_digest(p), "n": len(p), "at": int(time.time())}))


def typed_step_phrase(prompt):
    """True for a whole prompt the plugin itself answers as one of the person's steps (install, uninstall, sign-in,
    sync, main, every setting phrase on and off, and the CLI's person steps typed in Claude Code). XLI-489: the person
    gate refuses such a prompt up front when it did not come by the person's own typing. Steps only in context ("add
    <folder>", "do N", "N: text", "undo N", "make <name> private") are refused where they are handed to the checker
    (start_check, the visibility command). Never raises."""
    try:
        p = prompt if isinstance(prompt, str) else None
        if p is None or not p.strip() or len(p) > 4000:
            return False
        if any(r.fullmatch(p) for r in (INSTALL_RE, UNINSTALL_RE, SYNC_EMAIL_RE, SYNC_CODE_RE, FLEET_PROMPT_RE,
                                         COMPUTERS_PROMPT_RE, REMOVE_PROMPT_RE, MOVE_PROMPT_RE)):
            return True
        if (is_main_phrase(p) or standing_phrase(p) or timers_phrase(p) or self_update_phrase(p)
                or keep_phrase(p) or ab_kind(p) or est_onoff_kind(p) or est_recalc_kind(p) or cli_step_phrase(p)):
            return True
        if onboard_phrase(p) in ("sync", "chats", "chats_off", "dds_deliver", IMPLEMENT_KIND):
            return True
        ph = status_phrase(p)
        return ph is not None and ph[0] in ("leave", "here_off", "back_on", "add_ds")
    except Exception:  # noqa: BLE001
        return False


def joined_prompt_line(inp):
    """The one line for a prompt that is the last blocked one with the person's own step joined onto it, or None."""
    sid, p = _sid(inp), inp.get("prompt")
    if not sid or not isinstance(p, str):
        return None
    rec = read_json(_blocked_prompt_path(sid), None)
    if not isinstance(rec, dict) or not isinstance(rec.get("n"), int) or not isinstance(rec.get("h"), str):
        return None
    if not _num_ok(rec.get("at")) or time.time() - rec["at"] > JOINED_FRESH or not 0 < rec["n"] < len(p):
        return None
    if not hmac.compare_digest(_prompt_digest(p[:rec["n"]]), rec["h"]):
        return None
    rest = p[rec["n"]:].strip()
    if not rest or "\n" in rest or len(rest) > 300 or not typed_step_phrase(rest) or typed_step_phrase(p):
        return None
    return JOINED_LINE.format(line=rest.replace("*", ""))
