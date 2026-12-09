# What stops an agent listening (S2's cause codes, plus no_hello worked out by the server), and the fix, for the person.
CAUSE_WORDS = {
    "permissions_denied_bash": ("its permission settings deny the datastash command",
                                f'on that computer, add "{DATASTASH_FIX_RULE}" under "permissions" > "allow" in its '
                                "Claude Code settings and remove the deny line"),
    "hook_disabled": ("its datastash hooks are off",
                      "on that computer, run claude plugin enable datastash, then restart Claude Code"),
    "network_blocked": ("it can't reach getdatastash.com",
                        "allow HTTPS to getdatastash.com in that computer's firewall or proxy"),
    "listener_stopped": ("its listener stopped", "start Claude Code in its folder again"),
    "no_hello": ("it never checked in after you allowed it",
                 "start Claude Code in its folder once; if this stays, run datastash doctor there"),
    "unknown": ("something on its computer stops it", "run datastash doctor there"),
}


def _one_line_name(v):
    return re.sub(r"\s+", " ", disp(v)).strip() if isinstance(v, str) else ""


def norm_listening(body):
    """The person status's waiting_agents, approve_url and not_listening, checked; None when the server sent neither."""
    if not isinstance(body, dict) or not any(k in body for k in ("waiting_agents", "not_listening")):
        return None

    def who(x):
        if not isinstance(x, dict):
            return None
        name = _one_line_name(x.get("name"))
        return {"name": name, "server": _one_line_name(x.get("server"))} if name else None
    waiting = [w for w in (who(x) for x in _list(body.get("waiting_agents"))) if w]
    quiet = []
    for x in _list(body.get("not_listening")):
        w = who(x)
        if w is None:
            continue
        causes = [c if c in CAUSE_WORDS else "unknown" for c in _list(x.get("causes")) if isinstance(c, str)]
        w["causes"] = list(dict.fromkeys(causes)) or ["unknown"]
        quiet.append(w)
    url = body.get("approve_url")
    if not (isinstance(url, str) and url.startswith(ORIGIN + "/") and re.fullmatch(r"[\x21-\x7e]{1,300}", url)):
        url = AGENTS_URL
    return {"waiting": waiting, "approve_url": url, "not_listening": quiet}


# --- XLI-388: datastash's own asks to the person (stalled hand-offs, stuck agents) and the defaults agents took

def _option_ok(o):
    """An option as the server wrote it (an agent's name or a fixed word): kept exactly, as the answer must match it."""
    return isinstance(o, str) and 0 < len(o) <= 200 and o.strip() != "" and not re.search(r"[\x00-\x1f\x7f]", o)


def _person_ask(kind, instance, text, options=(), agent="", **extra):
    if kind not in PERSON_ASK_KINDS or not (isinstance(instance, str) and re.fullmatch(GRANT_ID_RE, instance.lower())):
        return None
    text = _clean(text, 400)
    opts = list(options) if isinstance(options, (list, tuple)) else []
    if not text or not all(_option_ok(o) for o in opts) or (kind != "default" and not opts):
        return None
    return {"kind": kind, "instance": instance.lower(), "text": text, "options": opts, "agent": _clean(agent, 200), **extra}


def norm_person_asks(body):
    """The person status's own asks, checked, in the server's order: each stalled hand-off's ask (an agent's name),
    each stuck ask (circle, wait or chatter; circle and chatter also take the person's own words) and each default an
    agent took (undone with "undo N"). None when the server sent none of these blocks (an agent key's read)."""
    if not isinstance(body, dict) or not any(k in body for k in ("handoffs", "stuck", "defaults")):
        return None
    out = []
    for h in _list(body.get("handoffs")):
        a = h.get("ask") if isinstance(h, dict) else None
        if isinstance(a, dict) and a.get("kind") == "handoff":
            to = h.get("to") if _option_ok(h.get("to")) else None
            x = _person_ask("handoff", a.get("instance"), a.get("text"), a.get("options"), _one_line_name(h.get("from")),
                            **({"to": to} if to else {}))
            if x:
                out.append(x)
    for a in _list(body.get("stuck")):
        if isinstance(a, dict) and a.get("kind") in STUCK_KINDS:
            names = [_one_line_name(m.get("name")) for m in _list(a.get("agents")) if isinstance(m, dict)]
            x = _person_ask("stuck", a.get("instance"), a.get("text"), a.get("options"), ", ".join(n for n in names if n),
                            stuck=a["kind"])
            if x:
                out.append(x)
    for d in _list(body.get("defaults")):
        if isinstance(d, dict):
            ask = d.get("ask") if isinstance(d.get("ask"), dict) else {}
            took = ask.get("default")
            took = _clean(took, 160) if isinstance(took, (str, int, float)) and not isinstance(took, bool) else ""
            x = _person_ask("default", d.get("instance"), ask.get("text") or ask.get("id"), (), _one_line_name(d.get("agent")),
                            project=_clean(d.get("project"), 64), default=took)
            if x:
                out.append(x)
    return out


def _person_asks_of(c):
    """The person asks kept in the local copy, checked again (it is a file)."""
    v = c.get("person_asks") if isinstance(c, dict) else None
    out = []
    for x in _list(v):
        if not isinstance(x, dict):
            continue
        extra = {k: x[k] for k in ("to", "project", "default") if isinstance(x.get(k), str)}
        if x.get("kind") == "stuck":
            if x.get("stuck") not in STUCK_KINDS:
                continue
            extra["stuck"] = x["stuck"]
        if "to" in extra and not _option_ok(extra["to"]):
            continue
        y = _person_ask(x.get("kind"), x.get("instance"), x.get("text"), x.get("options"), x.get("agent"), **extra)
        if y:
            out.append(y)
    return out


def person_ask_line(n, a):
    """One numbered line for a person ask, and what to type."""
    if a["kind"] == "default":
        took = f": {a['default']}" if a.get("default") else ""
        return (f'{n}. Default taken by {_b(a["agent"])} on "{a["text"]}"{took}. Type "undo {n}" to reverse it.')
    opts = ", ".join(_clean(o, 80) for o in a["options"])
    words = " or your own words" if a["kind"] == "stuck" and a.get("stuck") in ("circle", "chatter") else ""
    return f'{n}. {a["text"]} Type "{n}: <one of: {opts}>"{words}.'


def _label(w):
    return w["name"] + (f' ({w["server"]})' if w.get("server") else "")


def _listening_of(c):
    v = c.get("listening") if isinstance(c, dict) else None
    return v if isinstance(v, dict) else {}


def listening_lines(c, waiting=True):
    """One short line for the agents waiting for the OK (with the link), one per agent not listening (what and the
    fix)."""
    v = _listening_of(c)
    out = []
    w = [x for x in v.get("waiting") or [] if isinstance(x, dict) and x.get("name")]
    if w and waiting:
        out.append(f"Not set up yet: {', '.join(_label(x) for x in w)}. Type /datastash:install in "
                   f"{'their sessions' if len(w) > 1 else 'its session'}.")
    for x in v.get("not_listening") or []:
        if not (isinstance(x, dict) and x.get("name")):
            continue
        words = [CAUSE_WORDS.get(c, CAUSE_WORDS["unknown"]) for c in x.get("causes") or ["unknown"]]
        out.append(f"Not listening: {_label(x)}: {'; '.join(a for a, _ in words)}. Fix: {'; '.join(b for _, b in words)}.")
    return out


def not_listening_morning(c):
    quiet = [x for x in _listening_of(c).get("not_listening") or [] if isinstance(x, dict) and x.get("name")]
    return [f"Not listening: {', '.join(_label(x) for x in quiet)}. The fix for each is below."] if quiet else []


# --- XLI-359: the morning lines (hours saved yesterday, then new agents waiting for the person's OK), from the server

MORNING_PATH = os.path.join(CONF, "morning.json")
