TIMERS_NOTE = "datastash note (timers; the person's own choice)"
TIMERS_ON_RULE = ("Timers are on (the person's own choice): set and move timers and check-backs (ledger_timer_set, check "
                  "back) without asking the person first, each time; a recurring timer needs no new OK each day.")
TIMERS_OFF_RULE = ("Timers are off (the person's own choice): ask the person before you set or move a timer or "
                   "check-back.")
TIMERS_ON_LINE = ("Timers are on: your agents set and move their timers and check-backs without asking you. To stop that, "
                  "type **turn off timers**.")
TIMERS_OFF_LINE = ("Timers are off: your agents ask you before they set or move a timer or check-back. To turn them back "
                   "on, type **turn on timers**.")
TIMERS_PHRASES = (
    ("off", re.compile(r"turn off (the |my )?timers|(the )?timers off")),
    ("on", re.compile(r"turn on (the |my )?timers|(the )?timers on")),
)


def timers_choice():
    """The person's timers choice here: {"on": bool, ...}, or None when never chosen."""
    v = read_json(CONSENT_PATH, {})
    v = v.get("timers") if isinstance(v, dict) else None
    return v if isinstance(v, dict) and isinstance(v.get("on"), bool) else None


def set_timers(on, how):
    whole = read_json(CONSENT_PATH, {})
    whole = whole if isinstance(whole, dict) else {}
    old = whole.get("timers") if isinstance(whole.get("timers"), dict) else {}
    whole["timers"] = dict(old, on=bool(on), at=int(time.time()), how=how)
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(whole))
    return bool(on)


def server_takes_timers():
    """True: the server takes timers_on and timers_off (x-live #519 is live; TIMERS_SERVER_CONTRACT)."""
    return True


def timers_server_said(body):
    """Record the server's own timers answer (a sync answer's "timers" field), when it gave one."""
    said = body.get("timers") if isinstance(body, dict) else None
    if said not in ("on", "off") or timers_choice() is None:
        return
    whole = read_json(CONSENT_PATH, {})
    whole["timers"] = dict(whole["timers"], server=said, server_at=int(time.time()))
    write_private(CONSENT_PATH, json.dumps(whole))


def timers_rule():
    """The AI's timers rule for the person's choice here ("" when never chosen)."""
    try:
        c = timers_choice()
    except Exception:  # noqa: BLE001
        return ""
    return "" if c is None else (TIMERS_ON_RULE if c["on"] else TIMERS_OFF_RULE)


def timers_phrase(text):
    """"off", "on" or None: only the person's whole short prompt counts."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    t = _phrase(text)
    k = next((k for k, r in TIMERS_PHRASES if r.fullmatch(t)), None)
    rest = _strip_lead(t) if k is None else None  # XLI-636: "dds <phrase>" too
    return next((k for k, r in TIMERS_PHRASES if r.fullmatch(rest)), None) if rest is not None else k


def timers_prompt_context(inp):
    """The UserPromptSubmit note for the person's typed "turn off timers" / "turn on timers", or None. Off is saved at
    once (it only makes agents ask more); on waits for the checker to see it typed by the person."""
    kind = timers_phrase(inp.get("prompt") if isinstance(inp, dict) else None)
    shape = hook_shape(inp) if kind is not None else None
    if shape is None:
        return None
    server = server_takes_timers()
    if kind == "on":
        if not start_check(shape, "timers_on", inp.get("prompt"), {}):
            return None
        call = ('Then call the datastash connector\'s `sync` tool once with action "timers_on" and nothing else. '
                if server else "")
        return (f"{TIMERS_NOTE}: the person asked to turn timers on; datastash turns them on once it has checked that "
                f"they typed it (a few seconds). Until then, ask before setting a timer. {call}Your whole reply is "
                f"exactly this line, word for word (keep its bold): \"{TIMERS_ON_LINE}\"")
    # XLI-489: off undoes the person's own choice, so it is their typed line too; the connector's timers_off call goes
    # out only once the checker found it (onboard_tool). XLI-518: it only makes agents ask more, so it applies at once.
    now = tighten_now(shape, "timers_off", inp.get("prompt"))
    if now is not None:
        return tighten_reply(TIMERS_NOTE, now, "", "timers_off" if server else None)
    if not start_check(shape, "timers_off", inp.get("prompt"), {}):
        return None
    return setting_check_ai(TIMERS_NOTE, "turn timers off", "timers_off" if server else None)


def linked_folder(agent, here):
    """The agent's linked folder that holds `here` (the closest), else `here`."""
    here = os.path.realpath(here)
    best = None
    for p in agent.get("projects") or []:
        rp = os.path.realpath(p)
        if _within(here, rp) and (best is None or len(rp) > len(best)):
            best = rp
    return best or here


def _project_name(folder):
    return _clean(os.path.basename(folder.rstrip("/")), 64) or "project"
