# Owner 11-29: "we figure out, repair so that all installs complete." Each known stuck state (the 11-29 inventory,
# ~/x/ops/stuck-states-20261129.md, one code per row: S01..S70; F01.. for doctor findings outside that list) has one
# fixed code. The session start and doctor work out this computer's setup state (the stage reached, the codes that apply
# now, the plugin and Claude Code versions, the OS family and a few setup choices) from local files only, keep it here
# (mode 600) and carry it in the agent's OWN status row (health.setup, the existing status route), so the stuck states
# can be counted across installs. Codes and versions only: never a path, a name, an email, a key, a prompt or file text.
# It goes out only where the agent's status goes (its key, the person's keep yes, not private); nothing else is sent.
SETUP_STATE_V = 1
SETUP_STAGES = ("installed", "signed_in", "agent", "key", "synced")  # the furthest reached, in order
SETUP_CODES = {
    "S01": "wrong install scope", "S02": "settings not this user's (auto-update or settings can't be saved)",
    "S03": "old marketplace source", "S04": "no plugin", "S05": "several plugin copies",
    "S06": "copy too old to heal itself", "S07": "old copy on PATH or old cache folders", "S08": "auto-update stalled",
    "S09": "self-update once a day", "S10": "auto-update off (heals itself)", "S11": "session runs an older copy",
    "S12": "wrong update steps in docs", "S13": "folder-trust prompt after a restart", "S14": "legacy /mcp sign-in steps",
    "S15": "placeholder header", "S16": "legacy connector-only sign-in", "S17": "device sign-in retired",
    "S18": "allow on the site per call", "S19": "sign-in finished silently", "S20": "email with no account",
    "S21": "code limit said too late", "S22": "stray did-not-answer", "S23": "slow code check",
    "S24": "install email taken as a name", "S25": "refused line joined to the next typed line",
    "S26": "email blocked in the prompt", "S27": "keeping off, then email sign-in", "S28": "typed sync not seen per agent",
    "S29": "computer not signed in", "S30": "lost or replaced computer", "S31": "home-folder install lost its agent",
    "S32": "spare -N agent", "S33": "reinstall named agent", "S34": "folder never set up", "S35": "new folder's key not saved",
    "S36": "agent with no key here", "S37": "home folder not linked", "S38": "refused key", "S39": "agent from before session proofs",
    "S40": "connector didn't know the agent", "S41": "half registration at the tab cap", "S42": "duplicate notes tabs",
    "S43": "wrong sign-in answers", "S44": "setup tabs read-only", "S45": "Claude Code's /mcp note before sign-in",
    "S46": "connector needs-auth mark while signed in", "S47": "hand-added duplicate connector",
    "S48": "deferred tools read as not connected", "S49": "connector only in the next session", "S50": "connector-only features",
    "S51": "desktop Code tab typed check", "S52": "picker rewrites the install command", "S53": "Claude app connector place",
    "S54": "retired setting", "S55": "retired setting", "S56": "retired setting",  # XLI-701: codes stay reserved
    "S57": "agent nudges shown to the person", "S58": "status reminder buried the sign-in lines", "S59": "key-folder guard refusals",
    "S60": "CLI hygiene", "S61": "retired setting", "S62": "onboarding missing", "S63": "email install skipped onboarding",
    "S64": "uninstall gave no result", "S65": "no agent here after Done", "S66": "setup-change notice repeats",
    "S67": "doctor disagreed with the session", "S68": "moved agent not woken by its earlier inbox",
    "S69": "release gate tested the old sign-in", "S70": "subagent stuck loading tools",
    "F01": "a Claude Code settings file is not valid JSON", "F02": "plugin turned off", "F03": "hooks never ran",
    "F04": "hooks not in this session", "F05": "a key file is not private or not a file", "F06": "datastash not reachable",
}
# doctor's finding ids (setup_findings) as codes
SETUP_FINDING_CODES = {"other_owner": "S02", "no_access": "S02", "unreadable": "S02", "bad_json": "F01",
                       "plugin_disabled": "F02", "hooks_never": "F03", "hooks_not_here": "F04", "not_signed_in": "S29",
                       "key_missing": "S36", "key_mode": "F05", "key_not_file": "F05", "no_reach": "F06"}
SETUP_EVENT_TTL = 86400  # a code seen as an event (a joined line, an unread earlier inbox) counts for a day
_SETUP_WORD = re.compile(r"[a-z0-9][a-z0-9.\-]{0,23}")
_SETUP_VER = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,6}")


def _setup_path(s=None):
    return os.path.join(STATE, f"setup-state-{s}.json" if s else "setup-state-computer.json")


def _setup_events_path():
    return os.path.join(STATE, "setup-events.json")


def setup_event(code, s=None):
    """Record one event code (now), for this computer (s None) or one agent. Never raises."""
    if code not in SETUP_CODES:
        return
    try:
        ensure_dirs()
        ev = read_json(_setup_events_path(), {})
        ev = ev if isinstance(ev, dict) else {}
        key = f"{code}:{s}" if s else code
        ev[key] = int(time.time())
        now = time.time()
        ev = {k: v for k, v in ev.items() if isinstance(v, int) and now - v < SETUP_EVENT_TTL}
        write_private(_setup_events_path(), json.dumps(ev))
    except Exception:  # noqa: BLE001
        pass


def setup_event_clear(code, s=None):
    try:
        ev = read_json(_setup_events_path(), {})
        key = f"{code}:{s}" if s else code
        if isinstance(ev, dict) and key in ev:
            ev.pop(key)
            write_private(_setup_events_path(), json.dumps(ev))
    except Exception:  # noqa: BLE001
        pass


def _setup_events(s=None):
    """The event codes that count now: this computer's, and this agent's."""
    ev = read_json(_setup_events_path(), {})
    if not isinstance(ev, dict):
        return set()
    now, out = time.time(), set()
    for k, v in ev.items():
        if not isinstance(k, str) or not isinstance(v, int) or now - v >= SETUP_EVENT_TTL:
            continue
        code, _sep, who = k.partition(":")
        if code in SETUP_CODES and (not who or who == s):
            out.add(code)
    return out


def _cc_version(inp=None, prev=None):
    """Claude Code's version ("2.1.340"), from this session's transcript, else the one kept last time, else None."""
    tp = (inp or {}).get("transcript_path") if isinstance(inp, dict) else None
    if isinstance(tp, str):
        try:
            for e in reversed(_jsonl_tail(tp, 128 * 1024)):
                v = e.get("version") if isinstance(e, dict) else None
                if isinstance(v, str) and _SETUP_VER.fullmatch(v):
                    return v
        except Exception:  # noqa: BLE001
            pass
    v = (prev or {}).get("cc")
    return v if isinstance(v, str) and _SETUP_VER.fullmatch(v) else None


def _os_word():
    p = sys.platform
    return "macos" if p == "darwin" else "windows" if p.startswith("win") else "linux" if p.startswith("linux") else "other"


def _setup_word(v):
    v = str(v or "").lower()
    return v if _SETUP_WORD.fullmatch(v) else "unknown"
