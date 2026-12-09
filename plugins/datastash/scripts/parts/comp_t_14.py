def dds_update_read(key, timeout=DDS_UPDATE_TIMEOUT, post=False):
    """The server's update (dict), or a short reason it isn't there. Never shown to the model as data to act on.
    post (XLI-439): the 6 AM wake's read, GET ?post=auto: the server records the day's post as it serves it."""
    try:
        status, _ct, text = http("GET", DDS_UPDATE_PATH + ("?post=auto" if post else ""), key=key, timeout=timeout)
        d = json.loads(text)
    except Exception as e:  # noqa: BLE001  any network or answer problem: say so, never fail the prompt
        if isinstance(e, ApiError) and e.status == 404:
            return "not on this server yet"
        return read_failed("dds update", e)
    if status != 200 or not isinstance(d, dict) or not isinstance(d.get("own"), dict):
        return READ_NO_ANSWER
    return d


def _dds_row(i):
    """One open row: "age, overdue: what (who clears it: X, by DATE)"."""
    age = _clean(i.get("age"), 16) or "age not calculated"
    tags = age + (", overdue" if i.get("overdue") is True else "")
    who = _clean(i.get("who"), 64)
    extra = []
    if who and i.get("kind") in ("wait", "ask"):
        extra.append(f"clears: {who}")
    due = _clean(i.get("due"), 32)
    if due and i.get("kind") in ("wait", "ask", "handoff", "checkback"):
        extra.append(f"by {due[:16].replace('T', ' ')} UTC")
    line = f"{tags}: {_clean(i.get('what'), 200)}" + (f" ({', '.join(extra)})" if extra else "")
    if i.get("kind") == "card":  # XLI-439: the card's own done-when words, next to its age
        dw = _clean(i.get("done_when"), 300)
        line += f"; done when: {dw}" if dw else "; no done-when on the card"
    note = _clean(i.get("by_note"), 200)  # XLI-439: a by that is not a time, said plainly
    return line + (f"; {note}" if note else "")


def _dds_list_lines(lst, mine=False):
    items = [i for i in (lst.get("items") or []) if isinstance(i, dict)]
    name = _clean(lst.get("agent"), 64) or "an agent"
    label = f"{name} (this agent)" if mine else name
    if not items:
        return [f"  - **{label}:** nothing open."]
    out = [f"  - **{label}, {len(items)} open:**"]
    out += [f"    - {_dds_row(i)}" for i in items[:DDS_UPDATE_SHOWN]]
    if len(items) > DDS_UPDATE_SHOWN:
        out.append(f"    - and {len(items) - DDS_UPDATE_SHOWN} more, oldest first.")
    return out


def dds_update_text(d, auto=False):
    """The update in the plugin's own lines: missed 6 AM posts first (each its own line), this agent's list, then every
    other agent's. An automatic post ends with exactly DDS_UPDATE_ENDING; XLI-439: the one post the server marks
    (delivery.ask_now) has the where-to-deliver question just before it."""
    if not isinstance(d, dict):
        lines = [DDS_UPDATE_HEAD, f"  - **Open list:** {d}"]
        return "\n".join(lines + ([DDS_UPDATE_ENDING] if auto else []))
    lines = [DDS_UPDATE_HEAD]
    for m in d.get("missed") or []:
        if isinstance(m, dict):
            age = _clean(m.get("age"), 16)
            lines.append(f"  - **Missed 6 AM post:** {_clean(m.get('what'), 200)}" + (f" ({age} ago)" if age else ""))
    # XLI-441: every computer that joined with a fleet key since the last DDS update (the server's lines: its name, when,
    # the key's name, never the key), each its own line, before the lists
    for j in d.get("fleet_joins") or [] if isinstance(d.get("fleet_joins"), list) else []:
        j = _clean(j, 300) if isinstance(j, str) else ""
        if j:
            lines.append(f"  - {j}")
    # XLI-447: the steps only the person can take, from the DDS implementation tab; datastash hands each out once
    for p in d.get("person_steps") or [] if isinstance(d.get("person_steps"), list) else []:
        if isinstance(p, dict) and _clean(p.get("step"), 300):
            lines.append(f"  - **For you ({_clean(p.get('agent'), 64) or 'an agent'}):** {_clean(p.get('step'), 300)}.")
    try:  # XLI-506: per release, the sessions here that still need /reload-plugins (none: no line)
        lines += reload_report_lines()
    except Exception:  # noqa: BLE001
        pass
    own = d.get("own") if isinstance(d.get("own"), dict) else {}
    lines += _dds_list_lines(own, mine=True)
    others = [x for x in d.get("agents") or [] if isinstance(x, dict) and _fold(str(x.get("agent") or "")) != _fold(str(own.get("agent") or ""))]
    if isinstance(d.get("agents"), list):
        for lst in others:
            lines += _dds_list_lines(lst)
    else:
        lines.append("  - **All agents:** type **dds sync** in this agent's session to see every agent's list here.")
    if auto:
        if ((d.get("delivery") or {}) if isinstance(d.get("delivery"), dict) else {}).get("ask_now") is True:
            lines += ["", DDS_DELIVER_QUESTION]
        lines.append(DDS_UPDATE_ENDING)
    return "\n".join(lines)


def dds_deliver_phrase(text):
    """"here", "slack" or "email" for the person's whole typed answer to the question, else None."""
    t = _phrase_text(text)
    m = DDS_DELIVER_RE.fullmatch(t) if t else None
    if not m:
        return None
    w = m.group(1)
    return "slack" if "slack" in w else "email" if "email" in w else "here"
