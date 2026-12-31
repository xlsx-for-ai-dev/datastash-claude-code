# XLI-1269b2: the person's own typed dds share / unshare / allow or stop agents step, once the checker found it typed,
# gives its one connector call the typed proof over person_step:<step>:<W>[:<X>] (x-live src/agents/person-step.ts).
PERSON_STEP_KIND = "person_step"
PERSON_STEP_TOOLS = {"share_create": "ledger_share_create", "share_revoke": "ledger_share_revoke",
                     "reach_allow": "ledger_agent_reach", "reach_stop": "ledger_agent_reach",
                     **{s: "ledger_recorder" for s in ("recorder_save", "recorder_edit", "recorder_copy", "recorder_delete", "recorder_run", "recorder_resume", "recorder_hand_off")}}
PERSON_STEP_RES = (
    ("share_create", re.compile(r"(?:dds|datastash)[:,]? (?:share|make a read-only share link (?:to|of|for)"
                                r"(?: my workbook)?) (.+)", re.I)),
    ("share_revoke", re.compile(r"(?:dds|datastash)[:,]? (?:unshare|stop share links? (?:of|to|for)) (.+)", re.I)),
    ("reach_allow", re.compile(r"(?:dds|datastash)[:,]? allow agents to share, export and delete (.+)", re.I)),
    ("reach_stop", re.compile(r"(?:dds|datastash)[:,]? stop agents sharing, exporting and deleting (.+)", re.I)),
    # XLI-1468 part 5: the owner's own sentence for a saved process (group 1 the name; copy and hand_off group 2 the second name)
    ("recorder_save", re.compile(r"(?:dds|datastash)[:,]? save (?:.+ )?as (.+)", re.I)),
    ("recorder_copy", re.compile(r"(?:dds|datastash)[:,]? copy (.+) as (.+)", re.I)),
    ("recorder_edit", re.compile(r"(?:dds|datastash)[:,]? in (.+?), (?:change|replace|add|remove|drop|move)\b.*", re.I)),
    ("recorder_delete", re.compile(r"(?:dds|datastash)[:,]? delete (.+)", re.I)),
    ("recorder_run", re.compile(r"(?:dds|datastash)[:,]? run (.+?)(?: for .+)?", re.I)),
    ("recorder_resume", re.compile(r"(?:dds|datastash)[:,]? (?:resume|go on with) (.+?)(?:, .+)?", re.I)),
    ("recorder_hand_off", re.compile(r"(?:dds|datastash)[:,]? give (.+) to (?:my reviewer )?(.+)", re.I)))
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
        if step in ("recorder_copy", "recorder_hand_off"):  # the second name rides as X, as one tab would
            tabs = [_person_step_name(m.group(2))]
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
