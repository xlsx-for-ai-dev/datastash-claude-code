# Each real wait of this computer's agents is recorded as it happens, from its own hooks and the server's own ask times:
#   notice    a notice arrived (the listener saw a new inbox item) until the agent next acted (its next tool call or the
#             next prompt in its main session);
#   subagent  a subagent started (the main session's Agent / Task call) until its result was read (a foreground call:
#             when it returned; one in the background: the main session's next step after the subagent stopped);
#   ask       an ask opened until the person answered it (datastash's own ask_opened and answer_given times, from the
#             agent's own event log);
#   idle      the agent's turn ended until the person typed the next prompt (a wake by anything else is not counted).
# Only labels and times are kept, never prompt, message, file or tool text. Rows go to the agent's own tabs "Waits: <name>"
# (key, label, start, end, seconds, dds) and "Waits per day: <name>" (one row per UTC day: the measured waiting, overlaps
# counted once, split by DDS on and off). The A/B switch: the person's typed **datastash dds off for a day** in an agent's
# session turns DDS's wake-ups off for that agent only, for 24 hours (its waits are still measured);
# **datastash dds on** ends it sooner. Actual time saved = waiting in the off window minus waiting in the same length of
# time right before it (DDS on), same agent, both measured. "datastash dds stats" shows only those measurements.
WAITS_LABELS = ("notice", "subagent", "ask", "idle")
WAITS_LABEL_WORDS = {"notice": "notice to next step", "subagent": "subagent to result read", "ask": "ask to answer",
                     "idle": "idle waiting on the person"}
WAITS_KEEP = 31 * 86400  # rows kept on this computer (sent ones); the tabs keep them all
WAITS_MIN_SECONDS = 1  # a wait under a second is not a wait
WAITS_SEND_EVERY = float(os.environ.get("DATASTASH_WAITS_SEND_EVERY", "300"))  # the listener's send, about every 5 min
WAITS_FIRST_SEND = float(os.environ.get("DATASTASH_WAITS_FIRST_SEND", "5"))  # the listener's first send, soon after it starts
WAITS_SOON = float(os.environ.get("DATASTASH_WAITS_SOON", "10"))  # a wait just closed goes out about this soon (background)
WAITS_SOON_ROUNDS = 6  # the background send goes round again while rows came in meanwhile, at most this often
WAITS_KICK_HOLD = 300  # a background send started this recently (and not done) is not started again
WAITS_ACT_EVERY = 30  # a session's last activity is written at most this often from its tool calls (always at a turn end)
WAITS_TIMELINE_PAGES = 20  # event-log pages read per send (50 events each); the rest at the next send
WAITS_SID_RECHECK = 600  # a session with no agent of its own is looked up again after this long
WAITS_TAB = "Waits: {name}"
WAITS_DAY_TAB = "Waits per day: {name}"
WAITS_PAGE = 200
AGENT_EVENTS_PATH = "/api/v1/agent/events"  # XLI-366: the agent's own event log (ledger_agent_status "timeline")
AB_PATH = os.path.join(CONF, "dds-ab.json")  # {"agents": {slug: [{"from", "until", "by"}]}} (the person's typed switch)
AB_LENGTH = 86400
AB_RECHECK_SECONDS = float(os.environ.get("DATASTASH_AB_RECHECK_SECONDS", "60"))  # a held wake looks again this often
AB_KINDS = ("dds_ab_off", "dds_ab_on")
AB_OFF_RE = re.compile(r"\s*(?:datastash\s+)?(?:dds|datastash)\s+off\s+for\s+(?:a|one|1)\s+day\s*[.!]?\s*", re.I)
AB_ON_RE = re.compile(r"\s*(?:datastash\s+)?(?:dds|datastash)\s+(?:back\s+)?on\s*[.!]?\s*", re.I)
AB_OFF_SAYING = "Turning DDS wake-ups off for this agent for 24 hours once the plugin checks you typed it."
AB_ON_SAYING = "Turning DDS wake-ups back on for this agent once the plugin checks you typed it."
AB_OFF_DONE = ("DDS wake-ups are off for {agent} until {until}. Its waits are still measured. Type **dds on** "
               "to turn them back on sooner, and **dds stats** to see the measured difference.")
AB_OFF_ALREADY = "DDS wake-ups are already off for {agent} until {until}. Nothing changed."
AB_ON_DONE = "DDS wake-ups are on again for {agent}."
AB_ON_ALREADY = "DDS wake-ups were already on for {agent}. Nothing changed."
AB_NO_AGENT = "This folder has no datastash agent, so nothing changed. Type **/datastash:install** first."
AB_NOT_READ = "The plugin could not read this prompt, so nothing changed. Type it again on its own."
STATS_HEAD = "DDS stats (measured waits only, days in UTC)"
STATS_NONE = "  - **Measured waits:** none recorded on this computer yet."
STATS_NO_AB = ("  - **Measured difference:** no A/B day yet. To measure one, type **dds off for a day** in an "
               "agent's session; DDS wake-ups come back on by themselves after 24 hours.")
STATS_FOOT = ("Counted: a notice until the agent's next step, a subagent until its result was read, an ask until the "
              "person answered, and the agent idle until the person typed. Overlapping waits count once.")
STATS_DAYS = 7
_WAITS_SAW = {}  # per process: the hook's own session lookup, so a hook resolves its agent once


def _waits_path(s):
    """The small state: the waits still open, the asks not answered yet, the event log's place, the rows file's sent mark."""
    return os.path.join(STATE, f"waits-{s}.json")


def _waits_rows_path(s):
    """The finished waits, one JSON row a line, appended (only labels and times)."""
    return os.path.join(STATE, f"waits-{s}.rows")


def waits_rows(s, start=0):
    """(rows, end offset): the finished waits from byte offset start (a half-written last line waits for the next read)."""
    try:
        with open(_waits_rows_path(s), "rb") as f:
            f.seek(start)
            data = f.read()
    except OSError:
        return [], start
    whole = data[:data.rfind(b"\n") + 1]  # a half-written last line waits for the next read
    return waits_rows_from(whole), start + len(whole)


def _waits_read(s):
    st = read_json(_waits_path(s), None)
    st = st if isinstance(st, dict) else {}
    st["new"] = []
    if not isinstance(st.get("open"), dict):
        st["open"] = {}
    for k in ("idle", "sub", "act"):
        if not isinstance(st["open"].get(k), dict):
            st["open"][k] = {}
    if not isinstance(st.get("asks"), dict):
        st["asks"] = {}
    return st


def _waits_update(s, fn):
    """Read, change and write one agent's waits under its lock. fn(st) answers True when it changed anything."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", str(s or "")):
        return None
    ensure_dirs()
    lock = open(_waits_path(s) + ".lock", "a")
    try:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        st = _waits_read(s)
        changed = fn(st)
        new = st.pop("new", [])
        kick = False
        if new:
            fd = os.open(_waits_rows_path(s), os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "a") as f:
                f.write("".join(json.dumps(r) + "\n" for r in new))
            kick = _waits_kick_due(st, s)
        if changed or new:
            st.setdefault("since", time.time())
            write_private(_waits_path(s), json.dumps(st))
    finally:
        lock.close()
    if kick:
        _waits_kick(s)
    return st


def _waits_kick_due(st, s):
    """Under the waits lock, after new rows: True (and marked) when a background send should start for them now, so a
    closed wait reaches the tabs soon whatever the listener does (one at a time; none for a private agent)."""
    if WAITS_SOON < 0 or WAITS_SEND_EVERY <= 0 or os.environ.get("DATASTASH_NO_NETWORK") == "1":
        return False
    if _waits_num(st.get("kick_at")) and time.time() - st["kick_at"] < WAITS_KICK_HOLD:
        return False  # one is on its way: it takes these rows too before it ends
    agent = read_json(conf_path(s), None)
    if not isinstance(agent, dict) or not agent.get("workbook_id") or agent.get("via") \
            or is_person(dict(agent, slug=s)) or not shares_from(dict(agent, slug=s)):
        return False
    st["kick_at"] = time.time()
    return True


def _waits_kick(s):
    try:
        spawn_detached([sys.executable, os.path.realpath(__file__), "waits-send", s], HOME)
    except OSError as e:
        log(s, f"waits: background send not started ({type(e).__name__})")
        _waits_update(s, lambda st: st.pop("kick_at", None) is not None)
