# XLI-1269b2: the person's own typed dds share / unshare / allow or stop agents step, once the checker found it typed,
# gives its one connector call the typed proof over person_step:<step>:<W>[:<X>] (x-live src/agents/person-step.ts).
PERSON_STEP_KIND = "person_step"
PERSON_STEP_TOOLS = {"share_create": "ledger_share_create", "share_revoke": "ledger_share_revoke",
                     "reach_allow": "ledger_agent_reach", "reach_stop": "ledger_agent_reach"}
PERSON_STEP_RES = (
    ("share_create", re.compile(r"(?:dds|datastash)[:,]? (?:share|make a read-only share link (?:to|of|for)"
                                r"(?: my workbook)?) (.+)", re.I)),
    ("share_revoke", re.compile(r"(?:dds|datastash)[:,]? (?:unshare|stop share links? (?:of|to|for)) (.+)", re.I)),
    ("reach_allow", re.compile(r"(?:dds|datastash)[:,]? allow agents to share, export and delete (.+)", re.I)),
    ("reach_stop", re.compile(r"(?:dds|datastash)[:,]? stop agents sharing, exporting and deleting (.+)", re.I)))
PERSON_STEP_NAME_RE = re.compile(r"[^\[\]`\"\x00-\x1f]+")


def name_key(s):
    """x-live's nameKey: trimmed as JS trims (U+FEFF too), NFC, upper then lower, NFC."""
    s = s.strip(" \t\n\r\x0b\x0c\u00a0\ufeff").strip()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).upper().lower())


def _person_step_name(name):
    """A workbook or tab name as typed (a quoted one unwrapped), or None for one that is no plain name."""
    name = name.strip()
    if len(name) > 1 and name[0] == name[-1] and name[0] in "\"'":
        return name[1:-1].strip() or None
    if not PERSON_STEP_NAME_RE.fullmatch(name) or re.search(r" with |\binclude private\b", f" {name} ", re.I) \
            or re.match(r"(?:dds|datastash) ", name, re.I):
        return None
    return name


def person_step_phrase(text):
    """{"step", "W" (the workbook nameKey's sha256), "X" (named tabs: sorted keys' sha256)} for the whole prompt."""
    if not isinstance(text, str) or len(text) > 200 or "\n" in text.strip():
        return None
    t = re.sub(r"\s+", " ", text.strip()).rstrip(" .!?")
    for step, rx in PERSON_STEP_RES:
        m = rx.fullmatch(t)
        if not m:
            continue
        wb, tabs = m.group(1), None
        if step == "share_create":
            q = wb.find(wb[0], 1) if wb[0] in "\"'" else -1  # a quoted name always wins
            parts = [wb[:q + 1], wb[q + 7:]] if q > 0 and wb[q + 1:q + 7].lower() == " tabs " \
                else [wb] if q > 0 else re.split(r" tabs ", wb, maxsplit=1, flags=re.I)
            if len(parts) == 2:
                wb, tabs = parts[0], [_person_step_name(x) for x in parts[1].split(",")]
                if not all(tabs):
                    return None
        wb = _person_step_name(wb)
        if wb is None or not name_key(wb):
            return None
        keys = sorted((name_key(x) for x in tabs or ()), key=lambda s: s.encode("utf-16-be", "surrogatepass"))
        return {"step": step, "W": hashlib.sha256(name_key(wb).encode("utf-8")).hexdigest(),
                "X": hashlib.sha256("\n".join(keys).encode("utf-8")).hexdigest() if tabs else None}
    return None


def person_step_start(inp):
    """The prompt hook: hand the person's typed step to the checker. Adds no note; never raises."""
    try:
        shape = hook_shape(inp) if person_step_phrase(inp.get("prompt")) is not None else None
        if shape:
            start_check(shape, PERSON_STEP_KIND, inp["prompt"], {})  # the checker reads the step from the prompt
    except Exception as e:  # noqa: BLE001  never in the person's way
        log("status", f"person step: {type(e).__name__}")


def person_step_input(inp, args):
    """PreToolUse: args with agent_id and typed_proof for the one call the checked step names (used once), else None."""
    name = str(inp.get("tool_name") or "")
    sid = _sid(inp)
    if inp.get("hook_event_name") != "PreToolUse" or not HELD_TOOL_RE.fullmatch(name) or not sid \
            or not isinstance(args, dict):
        return None
    deadline = time.time() + 3
    while _checks_pending(sid, (PERSON_STEP_KIND,)) and time.time() < deadline:
        time.sleep(0.2)
    path = _grant_path(PERSON_STEP_KIND, sid)
    g = read_json(path, None)
    typed = g.get("typed") if isinstance(g, dict) else None
    if not isinstance(typed, dict) or not isinstance(g.get("at"), (int, float)) \
            or not 0 <= time.time() - g["at"] <= 120 or not grant_signed(PERSON_STEP_KIND, sid, g):
        return None
    step, pid, prompt, at = typed.get("step"), typed.get("pid"), typed.get("prompt"), typed.get("typed_at")
    if not name.endswith("__" + str(PERSON_STEP_TOOLS.get(step))) \
            or (step in ("reach_allow", "reach_stop") and args.get("action") != step[len("reach_"):]):
        return None
    if not (isinstance(pid, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-]{7,63}", pid) and isinstance(prompt, str)
            and isinstance(at, int) and not isinstance(at, bool) and at >= 0 and isinstance(typed.get("W"), str)):
        return None
    own = _own(inp)
    aid = own["agent_id"] if own is not None else folder_agent_id(project_of(inp), this_session(inp))  # as sync
    if not isinstance(aid, str) or not re.fullmatch(GRANT_ID_RE, aid.lower()) \
            or (args.get("agent_id") is not None and str(args.get("agent_id")).lower() != aid.lower()):
        return None
    got = _typed_key(own)
    if not got or not got[0] or not str(got[1]).startswith("grant:"):  # the login door only (v4 3.4)
        return None
    _drop(path)  # one use, before signing
    key, door = got
    action = f"person_step:{step}:{typed['W']}" + (f":{typed['X']}" if typed.get("X") else "")
    iat = int(time.time() * 1000)
    proof = typed_sync_proof(key, door, aid, action, pid, prompt, min(at, iat), iat)
    key = None
    return dict({k: v for k, v in args.items() if k != "typed_proof"}, agent_id=aid, typed_proof=proof)
