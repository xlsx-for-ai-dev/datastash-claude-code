def _asks_read():
    """checkin's asks (dict) on this computer's key, or a short reason it isn't there. 1019-reach: the same key as "status of
    all my agents" and show dds stats (_dds_key: the person's own, else this computer's agent key); the server answers an
    agent key's asks only after the person typed datastash sync for that agent. Never shown to the model."""
    key = _dds_key()
    if key is None:
        return "not connected on this computer yet"
    try:
        err, out = mcp_tool(key, "checkin", {}, timeout=DDS_TIMEOUT)
    except Exception as e:  # noqa: BLE001  any network or answer problem: say so, never fail the prompt
        return read_failed("show asks", e)
    if err:
        return read_refused("show asks", out)
    a = out.get("asks") if isinstance(out, dict) else None
    if not isinstance(a, dict) or not isinstance(a.get("items"), list):
        return "not on this server yet"
    return a


def asks_text(asks=None):
    """The "show asks" answer: one bullet per open ask, "N. Agent (of whom, blocking): the ask". XLI-519: the whole
    account, every item."""
    asks = _asks_read() if asks is None else asks
    if not isinstance(asks, dict):
        return "\n".join([ASKS_HEAD, f"  - **Asks:** {asks}"])
    lines = [ASKS_HEAD]
    items = asks_for(asks)
    lines += [asks_item_line(i) for i in items if not ask_old(i)]  # XLI-517: the current ones, then the old ones apart
    old = [i for i in items if ask_old(i)]
    if old:
        lines.append(ASKS_OLD_HEAD)
        lines += ["  " + asks_item_line(i) for i in old]
    if len(lines) == 1:
        lines.append(ASKS_NONE)
    else:
        if any(_answerable(i) for i in items):
            lines.append(ASKS_ANSWER_LINE)
        if any(_clearable(i) for i in items):
            lines.append(ASKS_CLEAR_LINE)
    return "\n".join(lines)


# --- XLI-438 (owner 11-28): the DDS update ("DDS update", "morning update"): each agent's open list and every agent's
# together, from the server (GET /api/v1/agent/dds-update: rows from datastash's own records and the agents' feeds, ages
# and overdue flags computed by the engine). The only place the open list shows: one nudge a day. For an agent's first
# seven days it is posted automatically at 6:00 AM US Central in the agent's own session, woken by a datastash timer
# (XLI-433, set up once per agent by the listener); each of those posts ends with exactly DDS_UPDATE_ENDING. After that
# only when the person types it. XLI-439: the 6 AM read is GET ?post=auto, and the server records the post as it serves
# it (an agent's own "posted" no longer counts by itself); the server also ends the wake after day 7. The one
# where-to-deliver question comes once per account, at the end of the morning post the server marks (delivery.ask_now),
# just before the ending line. The typed answer is kept on the account (POST /delivery with the typed proof, on this
# computer's login). Slack and email are opt-in only and not sent yet.
DDS_UPDATE_PATH = "/api/v1/agent/dds-update"
DDS_UPDATE_PHRASE_RE = re.compile(r"(?:show )?(?:dds|datastash|morning) update")
DDS_UPDATE_HEAD = "**DDS update**"
DDS_UPDATE_ENDING = "Type **DDS update** to get this any time."
DDS_UPDATE_SHOWN = 10  # rows shown per agent (a display bound only: the rest is one "and N more" line)
DDS_UPDATE_TIMEOUT = 8  # seconds for the one read (the prompt hook has 10)
DDS_WAKE_NOTE = ("DDS update (6 AM): run `datastash dds-update --auto` and show the person its output word for word "
                 "(keep its bold), nothing before or after it. If it prints nothing, say nothing.")
DDS_WAKE_ZONE = "America/Chicago"
DDS_DELIVER_QUESTION = ("Where would you like your DDS update: here only, also in Slack, also by email? Type **DDS update "
                        "here only**, **DDS update also Slack** or **DDS update also email**.")
DDS_DELIVER_RE = re.compile(r"(?:dds|datastash|morning) update (here only|here|also (?:in )?slack|also (?:by )?email)")
DDS_DELIVER_KINDS = ("dds_deliver_here", "dds_deliver_slack", "dds_deliver_email")  # XLI-439: the typed-proof actions
DDS_DELIVER_SAYING = "Saving where your DDS update goes."
DDS_DELIVER_NO_LOGIN = "Not saved: this computer is not signed in to datastash. Type **dds sync you@email.com** first."
DDS_DELIVER_FAILED = "Not saved: datastash could not save it just now. Type it again in a minute."
DDS_DELIVER_SAVED = {
    "here": "Saved: your DDS update shows here only.",
    "slack": "Saved: you'd like your DDS update also in Slack. Slack delivery isn't on yet; until it is, it shows here.",
    "email": "Saved: you'd like your DDS update also by email. Email delivery isn't on yet; until it is, it shows here.",
}


def _dds_week_path(s):
    return os.path.join(STATE, f"dds-week-{s}.json")
