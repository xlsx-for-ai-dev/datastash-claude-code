SYNC_TOOL_RE = re.compile(r"mcp__(.+)__sync")


def _sync_call(inp):
    """("sync" | "chats", tool input) for a call of a datastash connector's sync tool with action start or
    start_chatstash, else None."""
    name = str(inp.get("tool_name") or "")
    m = SYNC_TOOL_RE.fullmatch(name)
    if not m or not ("datastash" in m.group(1).lower() or _trusted_connector(inp, name)):
        return None
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    act = ti.get("action")
    return {"start": "sync", "start_chatstash": "chats", "timers_on": "timers",  # XLI-489: and the two offs
            "stop_chatstash": "chats_off", "timers_off": "timers_off"}.get(act if isinstance(act, str) else "")


# x-live #519 (XLI-413): the person's typed "datastash sync" (or "turn on timers", "save my sessions") rides on the
# connector's sync call as typed_proof, which the plugin adds here (the model never sees or makes one). The server
# (src/agents/typed-sync.ts) checks HMAC-SHA256 over TYPED_SYNC_LABEL, the door, the agent id, the action, the prompt id,
# sha256 of the typed text, typed_at and iat (ms), joined by newlines. The door is "grant:<grant id>" on this computer's
# datastash login (key: the login's answer key) or "connector" on a connector sign-in (key: the signing agent's answer
# key, minted through that sign-in). A valid start opens the login's reach and records the standing yes for timers,
# chats and functions for that agent, and turns session saving on; timers_on records the timers yes; start_chatstash the
# chats yes. Never printed, never logged.
TYPED_SYNC_LABEL = "datastash-typed-sync/v1"
TYPED_SYNC_ACTS = ("start", "start_chatstash", "timers_on")
