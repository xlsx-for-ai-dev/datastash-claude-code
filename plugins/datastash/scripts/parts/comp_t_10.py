STATUS_ALL_RES = [re.compile(p) for p in (
    r"(what is |what's |show |show me |give me )?(the )?status(es)? (of|for) (all )?(of )?my agents",
    r"(show |give me )?(all )?(of )?my agents'? status(es)?",
    r"what are (all )?(of )?my agents (doing|up to|working on)",
    r"how are my agents doing",
)]
STATUS_DETAILS_RE = re.compile(r"(give me |show me |show )?(the )?(full context|context|more|details|detail) (of|on|for|about) #?(\d{1,3})"
                               r"|(details|more) #?(\d{1,3})")
STATUS_MORE_OF_RE = re.compile(r"(?:show )?more of #?(\d{1,3})")  # XLI-339
STATUS_MORE_ON_RE = re.compile(r"more (on|about|for) ([a-z0-9][a-z0-9 ._\-]{0,63})")
STATUS_BARE_RE = re.compile(r"status|statuses|status of all|all statuses")
STATUS_OF_RE = re.compile(r"(what is |what's |show |show me |give me )?(the )?status (of|for) ([a-z0-9][a-z0-9._\-]{0,63})")
DO_RE = re.compile(r"do #?(\d{1,3})")
ANSWER_NO_RE = re.compile(r"(?:no to|don'?t do|do not do) #?(\d{1,3})")  # XLI-310 item 2 (D1)
ANSWER_TEXT_RE = re.compile(r"(?:answer\s+)?#?(\d{1,3})\s*:\s*(\S.*)", re.S | re.I)  # XLI-415: "answer 2: yes" too
UNDO_RE = re.compile(r"undo #?(\d{1,3})")  # XLI-388: only against a default taken, on this session's list
CLEAR_RE = re.compile(r"clear #?(\d{1,3})")  # XLI-517: only against an item of this session's asks list
LEAVE_OFF_RE = re.compile(r"leave ([a-z0-9][a-z0-9 ._\-]{0,63}?) off(?: (?:datastash|dds))?|leave off ([a-z0-9][a-z0-9 ._\-]{0,63})"
                          r"|keep ([a-z0-9][a-z0-9 ._\-]{0,63}?) off (?:datastash|dds)")  # XLI-328: all are full OFF
HERE_OFF_RE = re.compile(r"(?:turn )?(?:datastash|dds) off(?: here| in this folder)?")
BACK_ON_RE = re.compile(r"put ([a-z0-9][a-z0-9 ._\-]{0,63}?) back on(?: (?:datastash|dds))?")
ADD_RE = re.compile(r"add ([a-z0-9~/][a-z0-9 ._\-/~]{0,70}?)( to (?:datastash|dds))?")
KEEP_PRIVATE_RE = re.compile(r"keep ([a-z0-9][a-z0-9 ._\-]{0,63}) private|make ([a-z0-9][a-z0-9 ._\-]{0,63}) private")
def _phrase(text):
    return re.sub(r"\s+", " ", text.strip()).strip(" .!?\"'`").lower() if isinstance(text, str) else ""


# XLI-636 (owner 12-03): typed dds and datastash are one word; "dds <phrase>" is the form we teach first
DDS_LEAD_RE = re.compile(r"(?:dds|datastash) (.+)")


def _strip_lead(t):
    """The rest of a normalised phrase after ONE leading "dds " or "datastash ", or None (no lead, or a second one)."""
    m = DDS_LEAD_RE.fullmatch(t) if isinstance(t, str) else None
    if not m or m.group(1).startswith(("dds ", "datastash ")):
        return None
    return m.group(1)


def status_phrase(text):
    """("all", None), ("details", n), ("more", agent), ("do", n), ("leave", name), ("private", name) or None: only the
    person's whole short prompt counts. XLI-337: no answers; "N: ..." is an ordinary prompt."""
    if not isinstance(text, str) or len(text) > 600:
        return None
    t = _phrase(text)
    if len(t) > 80:
        return None
    got = _status_bare(t)
    if got is None and _strip_lead(t) is not None:  # XLI-636: "dds status", "dds full context of N", "dds more of N"
        got = _status_bare(_strip_lead(t))
        got = got if got is not None and got[0] in ("all", "details", "more_of") else None
    return got


def _status_bare(t):
    if any(r.fullmatch(t) for r in STATUS_ALL_RES) or STATUS_BARE_RE.fullmatch(t):
        return "all", None
    m = STATUS_MORE_OF_RE.fullmatch(t)
    if m:
        return "more_of", int(m.group(1))  # XLI-339: the next screen of number N
    m = STATUS_DETAILS_RE.fullmatch(t)
    if m:
        return "details", int(m.group(5) or m.group(7))
    m = STATUS_MORE_ON_RE.fullmatch(t) or STATUS_OF_RE.fullmatch(t)
    if m and not m.group(m.re.groups).strip().isdigit():
        return "more", m.group(m.re.groups).strip()
    m = DO_RE.fullmatch(t)
    if m:
        return "do", int(m.group(1))
    m = LEAVE_OFF_RE.fullmatch(t)
    if m:
        return "leave", (m.group(1) or m.group(2) or m.group(3)).strip()
    if HERE_OFF_RE.fullmatch(t):
        return "here_off", None
    m = BACK_ON_RE.fullmatch(t)
    if m:
        return "back_on", m.group(1).strip()
    m = ADD_RE.fullmatch(t)
    if m:
        return ("add_ds" if m.group(2) else "add"), m.group(1).strip()
    m = KEEP_PRIVATE_RE.fullmatch(t)
    if m:
        return "private", (m.group(1) or m.group(2)).strip()
    return None


def answer_phrase(text):
    """XLI-310 item 2 (D1): (n, answer) for the person's whole prompt "do N" (yes), "no to N" / "don't do N" (no) or
    "N: <text>" (the text as typed), else None. It is an answer only against a fresh numbered view (the caller checks)."""
    if not isinstance(text, str) or len(text) > 4000:
        return None
    t = _phrase(text).replace("\u2019", "'")
    m = DO_RE.fullmatch(t)
    if m:
        return int(m.group(1)), "yes"
    m = ANSWER_NO_RE.fullmatch(t)
    if m:
        return int(m.group(1)), "no"
    m = ANSWER_TEXT_RE.fullmatch(text.strip())
    if m:
        return int(m.group(1)), m.group(2).strip()
    return None


def clear_phrase(text):
    """XLI-517: n for the person's whole prompt "clear N", else None."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    m = CLEAR_RE.fullmatch(_phrase(text))
    return int(m.group(1)) if m else None


def typed_clear_context(inp, text):
    """XLI-517: the prompt hook's answer to the person's typed "clear N" on an item of this session's fresh asks list (show
    asks or the welcome-back list), or None (not one: the prompt goes on as an ordinary one). Handed to the checker, which
    proves it typed in the transcript, signs it and sends it; nothing is sent from here."""
    n = clear_phrase(text)
    if n is None:
        return None
    sid = inp.get("session_id") if isinstance(inp.get("session_id"), str) and re.fullmatch(SID_RE, inp.get("session_id")) else None
    target = ((read_view(sid) or {}).get("numbers") or {}).get(str(n))
    if not (isinstance(target, dict) and target.get("show_ask")):
        return None
    agent = _clean(target.get("agent"), 64) or "the agent"
    item, wb = target.get("item"), target.get("item_workbook")
    if not (isinstance(item, str) and re.fullmatch(GRANT_ID_RE, item) and isinstance(wb, str) and re.fullmatch(GRANT_ID_RE, wb)):
        return {"show": CLEAR_NO_ITEM_LINE.format(n=n)}
    if not answer_key_kept():
        return {"show": ANSWER_NO_KEY_LINE}
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, "dismiss", text, {"workbook": wb, "item": item, "agent": agent, "n": n}):
        return None
    return CLEAR_NOTE.format(note=STATUS_NOTE, n=n, agent=agent)
