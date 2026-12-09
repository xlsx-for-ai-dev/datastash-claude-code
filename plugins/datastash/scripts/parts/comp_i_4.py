CMD_TOOL_RE = re.compile(r"mcp__.+__(ledger_agent_register|ledger_agent_key|ledger_agents_list|ledger_agents_note)")
CMD_NOTE = "datastash note (install and uninstall; the plugin's own steps)"
NO_CONNECTOR_LINE = "Type **dds sync you@email.com** on every machine you are using."  # XLI-427: no /mcp step; XLI-448: never retype /datastash:install
MINT_LINE = 'datastash made a key for "{name}" (this session). datastash is on for "{name}".'
ON_HEAD = "datastash is on for your agents:"
REMOVE_LINE = "To remove one or many: **/datastash:uninstall** and we'll show you the list of agents."
TPC_ON_LINE = "Time per card is on. To turn it off, type: **dds time-per-card off**"  # owner 11-24: ships on
PRIVATE_LINE = "To make one private: say **make <name> private**."  # X6 (owner 11-23)
PUBLIC_LINE = "To make one public: say **make <name> public**."
AFTER_INSTALL = [REMOVE_LINE, PRIVATE_LINE, PUBLIC_LINE]


def after_install(inp):
    """The lines under the install list: time per card's line too, unless this folder's agent typed it off."""
    try:
        off = tpc_choice(project_of(inp)) == "off"
    except Exception:  # noqa: BLE001
        off = False
    return AFTER_INSTALL + ([] if off else [TPC_ON_LINE])


def install_text(inp, rec, lst):
    """1.0.16: the install's final result, plain lines the model relays word for word: "Done. Datastash is on for
    <this agent>." (and time per card's line), the agent list, anything waiting for the person (one line each, with how
    to answer), then how to remove or make one private or public."""
    after = after_install(inp)
    tpc = [x for x in after if x == TPC_ON_LINE]
    name = show_name((rec or {}).get("name") or "")
    head = INSTALL_DONE_LINE.format(name=name) if name != "?" else "Done. Datastash is on."
    here = inp.get("cwd") if isinstance(inp, dict) and isinstance(inp.get("cwd"), str) else None
    au = autoupdate_install_line(here)
    lines = [" ".join([head] + tpc)] + ([au] if au else []) + list_lines(lst, ON_HEAD)
    wait = waiting_lines(rec)
    if wait:
        lines += [WAITING_HEAD] + wait
    try:  # XLI-500: an install leaves one datastash copy (in the background); a removal not told yet is told here
        one_copy_kick()
        gone = removed_copies_line()
    except Exception:  # noqa: BLE001  the install's answer never depends on it
        gone = None
    return "\n".join(lines + ([gone] if gone else []) + [x for x in after if x != TPC_ON_LINE]
                     + onboard_install_lines(inp))


# ------------------------------------------------------------------ 1.0.18: the install onboarding (owner 11-25, verbatim)
# After EVERY /datastash:install, one step at a time, each waiting for the person: the Done line and the agent list, then
# (while sync is off) the sync line; the person's typed "datastash sync" turns on keeping AND the connector's sync (held
# up to ONBOARD_PAD s while the hours counter finishes); "Synced..." and the status ask; their status; the feature list
# (owner 11-25: the typed "datastash sync" also turned session saving on, so the sessions line, no ask); their own hours line (from the local
# counter, never made up) and how to see the list again. The plugin writes every line; the model relays them word for word, or the
# plugin shows them itself. Phrases the person types are **bold**; where the plugin shows text itself (no markdown
# there) they are in quotes instead.
SYNC_TYPE_LINE = ("Type **dds sync** to keep your agents' status, what you tell them to remember, "
                  "and your data as you go.")  # XLI-502: the short form, once (XLI-545: the only form shown)
SYNCED_LINE = "Synced. Want to see what all your agents are doing right now? Say **status of all my agents**."
# The feature list (owner 11-25, verbatim; ONE place: add a group or a line here and every surface shows it). Each line
# is (name, what it does); the name is shown bold.
FEATURES = (
    ("Seeing your agents", (
        ("Datastash main", "one main session that sees and answers all your agents."),
        ("Status of all my agents", "every agent's progress in half a second."),
        ("Who's online", "which agents are working, waiting or gone."),
        ("Morning update", "what's waiting on you, in one place."))),
    ("Agents working together", (
        ("Answer my agents", "one reply, from anywhere, unblocks an agent."),
        ("Hand-offs", "one agent passes its work to another."),
        ("Private or public agents", "keep an agent's work to itself, or share it."),
        ("Claims", "two agents never take the same job."),
        ("Shared tabs", "agents working together set up a shared space."),
        ("Check back", "agents come back on time, without you chasing."),
        ("Stuck and wait detection", "no agent waits forever, and loops get flagged."))),
    ("Memory and answers", (
        ("Remember this", "tell one agent, and every agent knows."),
        ("Most-asked questions", "common answers are kept ready and fresh."),
        ("Instant answers", "formulas over your data, computed for you."),
        ("Lists", "\"keep a list of\u2026\", for leads, contacts, anything."),
        ("Alerts", "\"tell me when\u2026\", a watch on your data."))),
    ("Your stuff in one place", (
        ("Skills (skillstash)", "your Claude skills on every agent and every computer."),
        ("Chats (chatstash)", "all your AI chats in one searchable place."),
        ("Data", "anything you give your agents, kept and queryable, with export to spreadsheets."),
        ("Export feed", "a live feed of your data into other tools."))),
        # ("Files", "kept files, on paid plans.") waits: not live on the server yet (11-25)
    ("Staying safe and quiet", (
        ("Typed proof", "agents can't fake your yes."),
        ("Offline outbox", "nothing is lost if our server is down."),
        ("Auto-update", "always current, with nothing to type."))),
    ("Cost", (
        ("Time per card", "time and tokens for each piece of work."),)),
)


# Owner 11-25: two lines join the list once their server cards are live, each gated (shown only when its gate is on, in
# the same place as the server's one list, src/agents/feature-list.ts): (group, the line it goes after, name, text, gate).
FEATURES_GATED = (
    ("Seeing your agents", "Morning update", "Show asks", "every open ask across all your agents in one list.",
     "XLI-415"),
    ("Cost", "Time per card", "Show DDS stats", "the hours your agents waited, measured, with DDS on and off, any time.",
     "card 8b"),
)
FEATURES_LIVE = frozenset({"card 8b", "XLI-415"})  # the gates that are live on prod; add one here when its card ships (card 8b: 1.0.19; XLI-415 with it)


def features():
    """FEATURES with each gated line whose gate is live, in its place."""
    out = []
    for head, items in FEATURES:
        items = list(items)
        for g, after, n, t, gate in FEATURES_GATED:
            if g == head and gate in FEATURES_LIVE:
                at = next((i + 1 for i, (x, _t) in enumerate(items) if x == after), len(items))
                items.insert(at, (n, t))
        out.append((head, tuple(items)))
    return tuple(out)


def features_post():
    """The feature list as the person reads it: a header, then one "- **Name:** what it does" bullet per line."""
    return "\n\n".join(head + "\n" + "\n".join(f"  - **{n}:** {t}" for n, t in items) for head, items in features())


# owner 11-25 ("Chats: opt-out, not an ask"): the typed "datastash sync" also turns on saving the person's sessions
# (chatstash); after the feature list the plugin says so (verbatim), then the hours line and the functions line, last.
SESSIONS_ON_ONBOARD = ("We turned on saving your sessions. Type **do not save my sessions** if you don't want an easy and "
                       "fast way to see what you've done before.")
SESSIONS_ON_LINE = "Session saving is on. To stop it, type **do not save my sessions**."
SESSIONS_OFF_LINE = "Session saving is off. To turn it back on, type **save my sessions**."
FUNCTIONS_AGAIN_LINE = ("Everything in that list is already turned on for you. To see it again any time, type "
                        "**dds functions**.")
FUNCTIONS_PHRASE_RE = re.compile(r"(?:(?:datastash|dds) functions|functions (?:datastash|dds))")
DDS_STATS_PHRASE_RE = re.compile(r"(?:show )?(?:datastash )?dds stats|(?:show )?datastash stats")  # card 8b (owner 11-25); XLI-501
ASKS_PHRASE_RE = re.compile(r"show (?:my )?asks")  # XLI-415 (owner 11-25)
HOURS_LINE = ("Last week, we estimate you would have gotten **{x}** more hours of coding done using datastash. This week "
              "will be great!")
SYNC_NOT_TYPED_LINE = ("Not done: sync turns on only when you type **dds sync** yourself. Nothing changed.")
TIMERS_NOT_TYPED_LINE = "Not done: timers turn on only when you type **turn on timers** yourself. Nothing changed."
CHATS_NOT_TYPED_LINE = ("Not done: session saving turns on only when you type **save my sessions** yourself. Nothing "
                        "changed.")
# XLI-502 (owner 11-29): "dds sync" (and "sync dds") works everywhere "datastash sync" does, through the same checks
SYNC_WORDS = r"(?:(?:datastash|dds)\s+sync|sync\s+(?:datastash|dds))"  # XLI-518: two lines are one command too
SYNC_PHRASE_RE = re.compile(SYNC_WORDS)
CHATS_PHRASE_RE = re.compile(r"(?:save my sessions|save my chats|sync chatstash|chatstash sync)")
SESSIONS_OFF_RE = re.compile(r"(?:do not|don t|dont) save my (?:sessions|chats)")
ONBOARD_NOTE = "datastash note (onboarding; the plugin's own lines)"
ONBOARD_PAD = float(os.environ.get("DATASTASH_ONBOARD_PAD", "15"))  # owner 11-25: hold up to this long for the counter
GRANT_FRESH = 900  # a checked typed phrase opens its one connector call for this long
HOURS_PATH = os.path.join(CONF, "hours-estimate.json")  # totals only: {"hours", "plans", "agents", ...} or {"none": true}
HOURS_RUN_PATH = os.path.join(STATE, "hours-run.json")  # {"at": kick time}
HOURS_RUN_MAX = 300  # a run older than this without a result is taken as dead
HOURS_REUSE = 3600  # a result this recent is used again instead of counting again
HOURS_SCRIPT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "hours_count.py")
SYNC_TYPED_AI = (f"{ONBOARD_NOTE}: the person typed \"datastash sync\". The plugin checks it was typed by them and turns on "
                 "keeping. Call the datastash connector's `sync` tool once now with action \"start\" and nothing else. Do "
                 "not say its say_to_user, do_now lines or any offer: the plugin gives your whole reply after the call.")
CHATS_TYPED_AI = (f"{ONBOARD_NOTE}: the person typed \"save my sessions\". The plugin checks it was typed by them. Call the "
                  "datastash connector's `sync` tool once now with action \"start_chatstash\" and nothing else. Do not say "
                  "its say_to_user: the plugin gives your whole reply after the call.")
SYNC_THEN_CHATS_AI = (f"{ONBOARD_NOTE}: first call the datastash connector's `sync` tool once more, with action "
                      "\"start_chatstash\" and nothing else (the person's typed datastash sync turns on saving their "
                      "sessions too); do not say its say_to_user. Then: ")
ONBOARD_RELAY_AI = (f"{ONBOARD_NOTE}: your whole reply is exactly the text between the two lines below, word for word "
                    "(keep its bold), with nothing before or after it: no step narration, no summary. Then wait for the "
                    "person.\n----\n{text}\n----")
ONBOARD_AFTER_STATUS_AI = (f"{ONBOARD_NOTE}: after the status answer, end your reply with this text, word for word (keep "
                           "its bold), after a blank line, and nothing after it; then wait for the person:\n----\n{text}\n----")


def _plain_typed(text):
    """Text for a surface that shows no markdown (the plugin's own block): **phrase to type** becomes "phrase"; a bold
    number is just the number."""
    return re.sub(r"\*\*([^*]+)\*\*", lambda m: m.group(1) if re.fullmatch(r"[\d.,]+", m.group(1)) else f'"{m.group(1)}"',
                  text)


def _onboard_path(sid):
    return os.path.join(STATE, f"onboard-{sid}.json")


def onboard_state(sid):
    v = read_json(_onboard_path(sid), {}) if sid else {}
    return v if isinstance(v, dict) else {}


def onboard_set(sid, stage, **extra):
    if not sid:
        return
    try:
        ensure_dirs()
        write_private(_onboard_path(sid), json.dumps(dict(extra, stage=stage, at=int(time.time()))))
    except OSError:
        pass


def sync_on():
    """This computer's sync: the person's typed keep (Addendum 6 N2: never a server value) and the connector's sync,
    turned on from here after their typed "datastash sync"."""
    if keep_state() != "yes":
        return False
    v = read_json(CONSENT_PATH, {}).get("sync")
    return isinstance(v, dict) and v.get("on") is True


def sessions_on():
    """The person's session saving (chatstash) as last turned on or off from this computer: True, False or None."""
    v = read_json(CONSENT_PATH, {})
    v = v.get("sessions") if isinstance(v, dict) else None
    return v.get("on") if isinstance(v, dict) and isinstance(v.get("on"), bool) else None


def record_sessions(on):
    c = read_json(CONSENT_PATH, {})
    c = c if isinstance(c, dict) else {}
    c["sessions"] = {"on": bool(on), "at": int(time.time())}
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


def record_sync_on():
    c = read_json(CONSENT_PATH, {})
    c = c if isinstance(c, dict) else {}
    c["sync"] = {"on": True, "at": int(time.time())}
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


def onboard_install_lines(inp):
    """The install's last lines (every install): the sync line while sync is off, else the Synced line and its ask."""
    return onboard_lines(_sid(inp))


def onboard_lines(sid):
    """onboard_install_lines for a session id: the plugin's own steps (the email-code install, XLI-492) have no hook
    input, only the session."""
    if sync_on():
        onboard_set(sid, "status")
        return [SYNCED_LINE]
    onboard_set(sid, "sync")
    return [SYNC_TYPE_LINE]


def with_onboarding(line, sid, after=None):
    """XLI-492 (owner 11-25: after EVERY install's Done line): an install line the plugin shows itself (the email-code
    install and the install on an emailed-code login), with `after` (more of the Done line) and then the onboarding on
    lines of their own. The plugin's own surface shows no markdown: the Stop hook turns the bold into quotes."""
    return "\n".join([" ".join([line] + ([after] if after else []))] + onboard_lines(sid))


# --- the person's own hours (the local counter, scripts/hours_count.py): transcripts are read on this computer only;
# only its totals are kept (HOURS_PATH), never any text.

# XLI-501 (owner 11-29: "i only want measurements. no estimates please."): the counter is an estimate, so its install
# line ("Last week, we estimate ...") is hidden and the counter no longer runs, until measured numbers replace it (the
# measured waits: dds_stats_text).
HOURS_ESTIMATE_SHOWN = False


def hours_kick():
    """Start the counter in the background (at each install), unless a run is going or a result is recent. Not while
    the estimate is hidden (XLI-501)."""
    if not HOURS_ESTIMATE_SHOWN:
        return
    try:
        now = time.time()
        run = read_json(HOURS_RUN_PATH, {})
        at = run.get("at") if isinstance(run, dict) else None
        if isinstance(at, (int, float)) and now - at < HOURS_RUN_MAX and not _hours_done_since(at):
            return
        if os.path.exists(HOURS_PATH) and now - os.path.getmtime(HOURS_PATH) < HOURS_REUSE:
            return
        if not os.path.isfile(HOURS_SCRIPT):
            return
        ensure_dirs()
        write_private(HOURS_RUN_PATH, json.dumps({"at": now}))
        spawn_detached([sys.executable, "-I", HOURS_SCRIPT, "--out", HOURS_PATH], CONF)
    except Exception:  # noqa: BLE001  never in the install's way
        pass


def _hours_done_since(at):
    try:
        return os.path.getmtime(HOURS_PATH) >= at - 1
    except OSError:
        return False


def hours_running():
    if not HOURS_ESTIMATE_SHOWN:
        return False
    run = read_json(HOURS_RUN_PATH, {})
    at = run.get("at") if isinstance(run, dict) else None
    return isinstance(at, (int, float)) and time.time() - at < HOURS_RUN_MAX and not _hours_done_since(at)


def hours_wait(most=None):
    """Wait while the counter runs, up to `most` seconds (ONBOARD_PAD); never longer."""
    end = time.time() + (ONBOARD_PAD if most is None else most)
    while hours_running() and time.time() < end:
        time.sleep(0.25)


def hours_text():
    """The hours line from the counter's totals, or None: no result yet, no transcripts, or nothing to count. Never a
    made-up number. XLI-501: None while the estimate is hidden."""
    if not HOURS_ESTIMATE_SHOWN or hours_running():
        return None
    v = read_json(HOURS_PATH, None)
    if not isinstance(v, dict) or v.get("none"):
        return None
    h = v.get("hours")
    if not isinstance(h, (int, float)) or isinstance(h, bool) or h != h or h < 0.5:
        return None
    x = str(int(round(h))) if h >= 10 else (f"{h:.1f}".rstrip("0").rstrip("."))
    return HOURS_LINE.format(x=x)


def hours_status():
    """"ready", "none" (finished: no line will ever show) or "running"."""
    if hours_running():
        return "running"
    return "ready" if hours_text() else "none"


# --- the typed phrases: checked by the checker (cmd_status_verify) like every typed yes; each opens ONE connector call

def _phrase_text(text):
    # XLI-518: a short command typed across two lines ("datastash" then "sync") reads as one line
    if not isinstance(text, str) or len(text) > 80 or text.strip().count("\n") > 2:
        return None
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", text.lower())).strip()


def onboard_phrase(text):
    """"sync" for the person's whole prompt "datastash sync" / "sync datastash", "chats" for "save my sessions", "chats_off" for
    "do not save my sessions", "functions", else None."""
    t = _phrase_text(text)
    if not t:
        return None
    if SYNC_PHRASE_RE.fullmatch(t):
        return "sync"
    if CHATS_PHRASE_RE.fullmatch(t):
        return "chats"
    if SESSIONS_OFF_RE.fullmatch(t):
        return "chats_off"
    if FUNCTIONS_PHRASE_RE.fullmatch(t):
        return "functions"
    if DDS_STATS_PHRASE_RE.fullmatch(t):
        return "dds_stats"
    if ASKS_PHRASE_RE.fullmatch(t):
        return "asks"
    if DDS_UPDATE_PHRASE_RE.fullmatch(t):
        return "dds_update"  # XLI-438
    if dds_deliver_phrase(t) is not None:
        return "dds_deliver"  # XLI-438: the answer to the one where-to-deliver question
    if IMPLEMENT_PHRASE_RE.fullmatch(t):
        return IMPLEMENT_KIND  # XLI-503: the agent works through its own DDS implementation rows
    rest = _strip_lead(t)  # XLI-636: "dds save my sessions", "dds do not save my sessions", "dds show asks"
    kind = onboard_phrase(rest) if rest is not None else None
    return kind if kind in ("chats", "chats_off", "asks") else None
