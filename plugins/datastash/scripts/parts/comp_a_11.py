def read_consent():
    c = read_json(CONSENT_PATH, {})
    keep = c.get("keep") if isinstance(c.get("keep"), dict) else {}
    no = c.get("no") if isinstance(c.get("no"), dict) else {}
    off = c.get("off") if isinstance(c.get("off"), dict) else {}
    return {"keep": {k: v for k, v in keep.items() if isinstance(k, str)}, "no": {k: v for k, v in no.items() if isinstance(k, str)},
            "off": {k: v for k, v in off.items() if isinstance(k, str) and k.startswith("/")}}


def off_folders():
    """XLI-328: the folders the person left off on this computer, {folder: the name they used, or None}. A 0.9.x "no"
    record (the old "leave X off") reads as off too."""
    c = read_consent()
    out = {os.path.realpath(k): None for k in c["no"] if k.startswith("/")}
    for k, v in c["off"].items():
        name = v.get("name") if isinstance(v, dict) else None
        out[os.path.realpath(k)] = name if isinstance(name, str) else None
    return out


def is_off(folder):
    """True when folder (or a folder holding it) is off: no datastash call is made from it, no agent works there."""
    if not folder:
        return False
    try:
        here = os.path.realpath(folder)
        return any(_within(here, k) for k in off_folders())
    except (OSError, ValueError):
        return True  # can't tell: off only ever means less sharing


def keep_state():
    """This computer's answer for all its agents: "yes", "no" or None (not asked yet), from the person's own typed answer
    here only (the keep phrase, or yes / no to the question). A server value is never read (Addendum 6 N2)."""
    v = read_json(CONSENT_PATH, {}).get("all")
    if isinstance(v, dict) and isinstance(v.get("keep"), bool):
        return "yes" if v["keep"] else "no"
    return None


KEPT_KEYS = ("all", "server", "sync")  # the per-person keys every consent write keeps
# XLI-701 (owner 12-05): the removed main-session setting's two consent keys and its three local files, dropped once
# at a session start with no line to the person. Every other key stays as it was.
RETIRED_CONSENT_KEYS = ("clean", "clean_choices")
RETIRED_FILES = (os.path.join(CONF, "clean-watchers.json"), os.path.join(STATE, "clean-refusals.jsonl"),
                 os.path.join(STATE, "clean-legacy-told"))


def drop_retired_state():
    """XLI-701: drop the removed setting's local state (RETIRED_CONSENT_KEYS, RETIRED_FILES). The consent file is
    written only when it holds one of those keys; nothing is said."""
    c = read_json(CONSENT_PATH, None)
    if isinstance(c, dict) and any(k in c for k in RETIRED_CONSENT_KEYS):
        write_private(CONSENT_PATH, json.dumps({k: v for k, v in c.items() if k not in RETIRED_CONSENT_KEYS}))
    for p in RETIRED_FILES:
        if os.path.lexists(p):
            _drop(p)


def record_keep_all(keep, how):
    """Record this computer's yes or no for all its agents; how must be "typed" (the person's checked typed words here)."""
    if how != "typed":
        return
    c = read_json(CONSENT_PATH, {})
    c = c if isinstance(c, dict) else {}
    key = "all"
    old = c.get(key)
    if isinstance(old, dict) and old.get("keep") is keep:
        return
    c[key] = {"keep": bool(keep), "at": int(time.time())}
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


def consent_for(folder):
    """True when this folder (or the folder it is in) may be kept in datastash: a project the person named stays as
    they said (a no is never overridden); otherwise this computer's yes for all its agents."""
    if not folder or is_off(folder):
        return False
    here = os.path.realpath(folder)
    c = read_consent()
    if any(_within(here, os.path.realpath(k)) for k in c["keep"]):
        return True
    if any(_within(here, os.path.realpath(k)) for k in c["no"]):
        return False
    return keep_state() == "yes"


def record_consent(keep, no):
    whole = read_json(CONSENT_PATH, {})
    c = read_consent()
    c.update({k: v for k, v in (whole if isinstance(whole, dict) else {}).items() if k in KEPT_KEYS})
    now = int(time.time())
    for f in keep:
        c["keep"][os.path.realpath(f)] = now
        c["no"].pop(os.path.realpath(f), None)
    for f in no:
        if os.path.realpath(f) not in c["keep"]:
            c["no"][os.path.realpath(f)] = now
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


def record_left_off(folders, name=None):
    """The person's "leave <name> off" (XLI-328: full OFF, D4): these folders are off, even when named before. It only
    makes agents share less, so the words alone do it. The "no" record stays beside "off" for an older plugin."""
    whole = read_json(CONSENT_PATH, {})
    c = read_consent()
    c.update({k: v for k, v in (whole if isinstance(whole, dict) else {}).items() if k in KEPT_KEYS})
    now = int(time.time())
    for f in folders:
        c["keep"].pop(os.path.realpath(f), None)
        c["no"][os.path.realpath(f)] = now
        c["off"][os.path.realpath(f)] = {"at": now, "name": name if isinstance(name, str) else None}
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


def record_back_on(folders):
    """The person's own typed "put <name> back on datastash" (checked by the checker): these folders are on again."""
    whole = read_json(CONSENT_PATH, {})
    c = read_consent()
    c.update({k: v for k, v in (whole if isinstance(whole, dict) else {}).items() if k in KEPT_KEYS})
    for f in folders:
        rp = os.path.realpath(f)
        for m in ("no", "off"):
            for k in [k for k in c[m] if os.path.realpath(k) == rp]:
                c[m].pop(k, None)
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(c))


# --- XLI-328: OFF folders. "leave X off" (and "keep X off datastash", "datastash off") is full OFF on this computer:
# no datastash call from that folder (no sign-in or count at session start, no listener, hello, heartbeat, enroll,
# status, seed, map share or lookup counting), and the PreToolUse hook denies every datastash connector call there.
# Claude Code runs the connector's headersHelper in the plugin's own folder with no project folder, so the helper
# can't tell an off folder: the hook is the fallback (a deny of the whole server, not a list of tools). The folder's
# agent is switched off on datastash with its own key; its key and config move to the off folder (nothing deleted).
# Off stops a careless agent, not a hostile program running as the same user.
OFF_SWITCH_TIMEOUT = 5  # seconds for the one switch-off call (the prompt hook has 10)
OFF_OK = 'OK: "{name}" is off datastash on this computer: no status, no messages and no datastash calls from that folder.'
OFF_SWITCHED = "It is switched off on datastash too."
OFF_REFUSED = "Couldn't switch it off on datastash; it is off on this computer."
OFF_WAITING = "It is off on this computer. On {url}, press Don't allow next to it."
OFF_BACK = 'To turn it back on, type "put {name} back on datastash".'
OFF_CHECK_LINE = ("datastash note (local; information only): datastash is off in this folder (the person left it off): "
                  "no agent, no status and no datastash calls from here. Never register an agent, get a key or use the "
                  "datastash connector here.")
OFF_DENY = ("datastash is off in this folder: the person left it off, so no datastash connector call runs here. Don't "
            "retry it or work around it; only the person can turn it back on (they type \"put <name> back on datastash\").")
OFF_REFUSAL = ("{folder} is off datastash: the person left it off on this computer, so no agent is set up or linked "
               "there (the person types \"put <name> back on datastash\" to turn it back on)")
INSTALL_UPDATED_PATH = os.path.join(STATE, "status-install-updated")  # the updated list after an answer: shown once


def off_here(inp):
    """True when this hook's session works in a folder the person left off (its project folder or its cwd)."""
    inp = inp if isinstance(inp, dict) else {}
    cwd = inp.get("cwd") if isinstance(inp.get("cwd"), str) else None
    return any(is_off(f) for f in (os.environ.get("CLAUDE_PROJECT_DIR"), cwd) if f)


def off_connector_deny(inp):
    """PreToolUse: the deny for a datastash connector call (any datastash MCP server, by name or by its URL, or any ledger_ tool) in a folder
    the person left off, else None. XLI-328 card 3: also in a private folder, except on the plugin's own connector once
    this session's helper handed it the folder's agent key (a claude.ai connector carries the person's login)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse":
        return None
    name = inp.get("tool_name")
    if not isinstance(name, str) or not name.startswith("mcp__"):
        return None
    server, _, tool = name[5:].partition("__")
    why = OFF_DENY if off_here(inp) else (PRIVATE_DENY if private_here(inp) else None)
    if why is None:
        return None
    if "datastash" not in server.lower() and not tool.startswith("ledger_"):
        # a ledger_ tool is datastash's own, on any server: a claude.ai connector the person renamed is in no local config
        cfg = _mcp_configs(inp).get(server)
        if cfg is None or not _server_carries_datastash(cfg):
            return None
    if why is PRIVATE_DENY and server == PLUGIN_SERVER and _helper_served(inp):
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": why}}
