# the server (checkin's asks): sorted by agent, blocking first, plain numbers 1, 2, 3. The asks are the agents' words, shown
# on one line each (cleaned and cut); nothing is answered or changed here.
ASKS_HEAD = "Open asks"
ASKS_NONE = "  - **No open asks** across your agents."
ASKS_TEXT_MAX = 200
# XLI-517 (owner 12-01, the stale welcome-back list): every item shows its age; items whose hand-off, or the status they
# came from, is over 3 days old are "old": left out of the welcome-back list (one count line) and grouped apart under show
# asks; an agent with no update in 3 days (or whose key no longer works) is labelled; "clear N" takes one off the list (the
# server keeps it in the history and tells the agent). An older server sends no age, old or item: the age is worked out
# from since, every item is current (only the server's own old mark sets one apart: its since is when the ask first
# opened, not its last status), and clear N says it isn't there yet.
ASKS_OLD_HEAD = "  - **Old** (nothing new on these in 3 days):"
ASKS_CLEAR_LINE = "  - To take one off your list, type **clear N** (it stays in the history and the agent is told)."
WELCOME_OLD_LINE = "  - {n} older {items}: type **show asks**."


def _ask_age_s(i):
    """Seconds since the item opened (from since), or None."""
    t = _when(i.get("since")) if isinstance(i, dict) else None
    return max(0.0, time.time() - t) if t is not None else None


def ask_age(i):
    """The item's age in words: the server's, else worked out from since ("just now", "5 hours", "2 days"), or None."""
    a = i.get("age") if isinstance(i, dict) else None
    if isinstance(a, str) and a.strip():
        return _clean(a, 24)
    s = _ask_age_s(i)
    if s is None:
        return None
    if s < 3600:
        return "just now"
    if s < 86400:
        h = int(s // 3600)
        return f"{h} hour{'s' if h != 1 else ''}"
    d = int(s // 86400)
    return f"{d} day{'s' if d != 1 else ''}"


def ask_old(i):
    """True for an old item: only the server's own old mark. 1.0.90 review: with no old field (an older server, whose since
    is when the ask first opened, not its last status) the item is current and shows normally with its age."""
    return isinstance(i, dict) and i.get("old") is True


# XLI-519 (owner 12-01, "this stuff is really not helpful"): only what the person can act on. The server's own fields
# decide it (kind, of, blocking, instance, agent), never the words: an agent's ask to the person (kind person); a wait on
# the person (kind wait, of "you"); a stuck ask (kind stuck, asked of the person); a hand-off only once it stalled and its
# ask went to the person (kind handoff, blocking, with an instance), and then with the action he can take. A hand-off or
# a wait between two agents stays between them. That filter is for the welcome-back list in an agent's own session: only
# that agent's own asks and waits on the person (agent is its registered name, unique per account ignoring case). show
# asks and the main view keep the whole account: every item, as in 1.0.90. "blocking" is said only of an ask the agent marked as stopping its work (kind person, blocking: no
# default to fall back on, or it needs the person).
ASK_STALLED_TAG = "stalled: to give it to another agent, type **{n}: that agent's name**"


def ask_stalled(i):
    """A hand-off not picked up whose stall ask went to the person (the server marks it blocking with an instance)."""
    return isinstance(i, dict) and i.get("kind") == "handoff" and i.get("blocking") is True and _answerable(i)


def ask_for_person(i):
    """True for an item the person can act on (see above); an unknown kind only when it has an ask to answer."""
    if not isinstance(i, dict):
        return False
    k = i.get("kind")
    if k in ("person", "stuck"):
        return True
    if k == "wait":
        return i.get("of") == "you"
    if k == "handoff":
        return ask_stalled(i)
    return _answerable(i)


def ask_own(i, own):
    """True for this agent's own ask to the person, or its own wait on the person (own: its registered name)."""
    return (isinstance(own, str) and _fold(own) != "" and ask_for_person(i) and i.get("kind") in ("person", "wait")
            and _fold(str(i.get("agent") or "")) == _fold(own))


def asks_for(asks, own=None):
    """The numbered items of a checkin asks list this view shows: own None, the whole account's, every item (show asks,
    the main view); else only that agent's own, and only what the person can act on."""
    every = [i for i in (asks.get("items") or [] if isinstance(asks, dict) else [])
             if isinstance(i, dict) and isinstance(i.get("n"), int) and not isinstance(i.get("n"), bool)]
    return every if own is None else [i for i in every if ask_own(i, own)]


def ask_blocking(i):
    """XLI-519: only an ask the agent marked as stopping its work."""
    return i.get("kind") == "person" and i.get("blocking") is True


def asks_item_line(i):
    """One list line: "N. Agent (of whom, blocking, 2 days; last update 4 days ago): the ask"."""
    tags = f"of {_clean(i.get('of'), 64) or 'you'}" + (", blocking" if ask_blocking(i) else "")
    age = ask_age(i)
    if age:
        tags += f", {age}"
    q = i.get("quiet")
    if isinstance(q, str) and q.strip():
        tags += f"; {_clean(q, 60)}"
    if ask_stalled(i):
        tags += "; " + ASK_STALLED_TAG.format(n=i["n"])
    return f"  - **{i['n']}. {_clean(i.get('agent'), 64) or 'an agent'}** ({tags}): {_clean(i.get('ask'), ASKS_TEXT_MAX)}"


def _clearable(i):
    it, wb = i.get("item"), i.get("workbook_id")
    return (isinstance(it, str) and re.fullmatch(GRANT_ID_RE, it.lower()) is not None
            and isinstance(wb, str) and re.fullmatch(GRANT_ID_RE, wb.lower()) is not None)
