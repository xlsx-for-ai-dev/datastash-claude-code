def unannounced(agent):
    """(ids of new items the session was not told about yet, number of new items)."""
    with StateLock(agent["slug"]):
        st = load_state(agent)
        return [i for i in st["new"] if i not in set(st["announced"])], len(st["new"])


def announce_ids(agent, ids, wake_time=None):
    """Mark these items as announced, after the session was told about them. A wake also records its time (pacing),
    first judges the last wake (a sender none of whose items in it came back handled gets a longer pause before its
    items wake the session again; one handled item resets it), and records who sent the items of this wake."""
    with StateLock(agent["slug"]):
        st = load_state(agent)
        new = set(st["new"])
        if is_person(agent):
            # A person watch item is an arrival, told once: once told, it is done (the person reads it from datastash).
            new -= set(ids)
            st["new"] = sorted(new, key=_num)
            st["from"] = {k: v for k, v in st["from"].items() if k in new}
            st["where"] = {k: v for k, v in st["where"].items() if k in new}
            st["announced"] = sorted(set(st["announced"]) & new, key=_num)
            if wake_time is not None:
                st["last_wake"] = wake_time
            save_state(agent, st)
            return
        st["announced"] = sorted((set(st["announced"]) | set(ids)) & new, key=_num)
        if wake_time is not None:
            st["last_wake"] = wake_time
            _judge_last_wake(st)
            quiet = st["quiet"]
            woke = {}
            for i in ids:
                who = st["from"].get(i, "")
                woke[i] = who
                q = quiet.setdefault(who, {"idle": 0, "last": 0})
                q["last"] = wake_time
            st["woke"], st["woke_handled"] = woke, []
            for i in ids:  # XLI-1491: this notice starts the open message's re-wake spacing again
                if i in st["open"]:
                    st["open"][i]["last"] = wake_time
            st["quiet"] = {k: v for k, v in quiet.items() if v["idle"] > 0 or k in woke.values()}
        save_state(agent, st)


def _judge_last_wake(st):
    """Per sender of the last wake: none of its items handled since -> one more idle wake; any handled -> back to 0."""
    handled = set(st["woke_handled"])
    by = {}
    for i, who in st["woke"].items():
        by.setdefault(who, False)
        if i in handled:
            by[who] = True
    for who, any_handled in by.items():
        q = st["quiet"].setdefault(who, {"idle": 0, "last": 0})
        q["idle"] = 0 if any_handled else q["idle"] + 1


def sender_pause(idle):
    """How long a sender's items wait after its last wake before they may wake the session again: none while its wakes
    get handled; then WAKE_MIN_SECONDS doubled for each wake in a row that brought nothing handled, up to
    WAKE_IDLE_MAX_SECONDS. A pause only: every item is still read, counted and kept; nothing is refused or dropped."""
    if idle <= 0:
        return 0.0
    return min(WAKE_MIN_SECONDS * (2 ** min(idle, 20)), WAKE_IDLE_MAX_SECONDS)


def due_ids(agent, ids, now):
    """Split unannounced ids into (those that may wake the session now, the time the next paused one may)."""
    if is_person(agent):
        return list(ids), None  # the person's own session: no per-sender pause
    st = load_state(agent)
    wake, next_at = [], None
    for i in ids:
        q = st["quiet"].get(st["from"].get(i, ""))
        at = 0 if q is None or i in st["open"] else q["last"] + sender_pause(q["idle"])  # XLI-1491: a counted message has no pause
        if at <= now:
            wake.append(i)
        elif next_at is None or at < next_at:
            next_at = at
    return wake, next_at


REWAKE_GAPS = (30, 60, 120, 300)  # XLI-1491: seconds after the last notice of a message still open: 30, 60, 120, then every 300


def open_rewake_due(agent, now):
    """(ids of open messages whose next re-wake is due, the time the next one is due or None). A message that has not had
    its first wake yet is left to that wake. Marks the due ones woken now."""
    with StateLock(agent["slug"]):
        st = load_state(agent)
        fresh = set(st["new"]) - set(st["announced"])
        due, next_at = [], None
        for i, e in st["open"].items():
            if i in fresh or not isinstance(e, dict):
                continue
            at = e.get("last", 0) + REWAKE_GAPS[min(int(e.get("n", 0)), len(REWAKE_GAPS) - 1)]
            if at <= now:
                due.append(i)
            elif next_at is None or at < next_at:
                next_at = at
        if due:
            for i in due:
                st["open"][i] = {"last": now, "n": int(st["open"][i].get("n", 0)) + 1}
            save_state(agent, st)
        return sorted(due, key=_num), next_at


def rewake_text(ids):
    """One plain line for a re-wake: ids only, never a body."""
    return (f"datastash plugin: message(s) {', '.join(ids[:10])} to you are still not answered. Answer each now with a reply "
            "(reply_to its id, kind chatter or done, never fyi), or `datastash step CARD STEP --answers ID`; a read or handled mark "
            "does not answer.")
