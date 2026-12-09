def _day_ok(d):
    return isinstance(d, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) is not None


def _morning_ok(m):
    return (isinstance(m, dict) and isinstance(m.get("day"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", m["day"]) is not None
            and isinstance(m.get("lines"), list) and bool(m["lines"]) and all(isinstance(x, str) for x in m["lines"]))


def take_morning(c):
    """The server's morning lines, once per local day: only when they are for today here and this machine has not shown
    them today. Taking them marks the day shown. [] otherwise (and on a day with no lines: nothing saved yesterday).
    XLI-375 review MEDIUM: the day is marked shown only once the server has answered for today (a person read today,
    with lines or none); until then nothing is taken, so the day's lines are never lost to an earlier status."""
    m = c.get("morning") if isinstance(c, dict) else None
    today = _today()
    server = list(m["lines"]) if _morning_ok(m) and m["day"] == today else []
    if not server and (c.get("morning_asked") if isinstance(c, dict) else None) != today:
        return []  # the server's answer for today has not arrived: wait for it, mark nothing
    extra = not_listening_morning(c)  # XLI-375 P2: after the server's lines, even on a day it sent none
    if not server and not extra:
        return []
    try:
        ensure_dirs()
        with StateLock("morning"):
            if read_json(MORNING_PATH, {}).get("shown") == today:
                return []
            write_private(MORNING_PATH, json.dumps({"shown": today}))
    except OSError:
        return []
    return [x for x in (_clean(v, 600) for v in server) if x and not MORNING_ESTIMATE_RE.search(x)] + extra


# XLI-501 (owner 11-29, "measurements only"): the server's estimated "saved you X hours" line is never shown
MORNING_ESTIMATE_RE = re.compile(r"\bsaved you\b.*\bhours?\b|\bhours?\b.*\bsaved\b", re.I)


def render_status_all(here, me, install=False, live_timeout=10, only=None, for_person=False):
    """The numbered list with how fresh the copy is; saves this session's view (the numbering for "full context of N").
    For the AI: framed as agent-written data. for_person (XLI-337): the text the plugin shows the person itself, from
    the local copy only (no network), starting with the list header so it reads as the answer."""
    sid = _sid_of(me)
    c, note = load_status(here, me, live_timeout=live_timeout, live=not for_person)
    out, numbers, wb = [], {}, None
    _PLAIN[0] = for_person
    try:
        sess = None if for_person else _status_where(here, me)[0]
    except Exception:  # noqa: BLE001
        sess = None
    _VIEWER[0] = sess["name"] if sess is not None and not is_person(sess) else None
    try:
        if c is not None:
            now = time.time()
            lines, numbers = status_list(c["agents"], now, only=only, person_asks=_person_asks_of(c))
            wb = c["workbook_id"]
            if only is not None and not lines:
                return []
            said = []
            if only is None and not install:
                said = take_morning(c)  # XLI-359: the first status of the person's day starts with these
                out += said
            # XLI-375 P2: waiting for the OK (unless the morning just said so) and not listening, with the fix
            url = _listening_of(c).get("approve_url") or AGENTS_URL
            quiet = listening_lines(c, waiting=not any(url in x for x in said)) if only is None else []
            changed = changed_lines(c, now)
            offer = lookup_offer_line(numbers) if not install and only is None else None
            if for_person:
                out.append(f"{STATUS_HEAD} {_freshness(c, now, note)}")
                if install:
                    out.append(INSTALL_HEAD)
                out += [STATUS_WORDS_LINE] + (lines or ["(no agent has written a status yet)"]) + quiet + changed
                if offer:
                    out.append(offer)
                if install:
                    out += list(INSTALL_TAIL) + [INSTALL_QUESTION]
                elif numbers:
                    out.append('Say "full context of N" for more on number N.')
            else:
                if install:
                    out.append(INSTALL_HEAD)
                out += _framed_block(lines or ["(no agent has written a status yet)"])
                if quiet:
                    out += _framed_block(quiet, what="Agents waiting for the person's OK or not listening, from datastash")
                if changed:
                    out += _framed_block(changed, what="Changed in the last hour, from the services' events")
                if install:
                    out += list(INSTALL_TAIL) + [INSTALL_QUESTION]
                if offer:
                    out.append(offer)
                out.append(_freshness(c, now, note))
        else:
            out.append(f"{STATUS_HEAD}: {note}." if for_person else f"{STATUS_NOTE}: {note}.")
    finally:
        _PLAIN[0] = False
        _VIEWER[0] = None
    if numbers:
        save_view(sid, wb, numbers)
    return out


def _page_path(sid):
    return os.path.join(STATE, f"status-page-{sid}.json")
