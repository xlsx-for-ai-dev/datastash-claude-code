def cmd_computers(_args):
    """`datastash computers` / `datastash computer remove NAME` in a terminal: only the person's own typed line in their
    Claude Code session does this."""
    print("datastash: type dds computers, or dds computer remove NAME, in your own Claude Code session; the "
          "plugin checks you typed it. Nothing was done.")
    return 2


def cmd_remove(_args):
    """XLI-511: `datastash remove NAME` in a terminal: only the person's own typed line in their Claude Code session does
    this."""
    print("datastash: type dds remove NAME in your own Claude Code session; the plugin checks you typed it. "
          "Nothing was done.")
    return 2


def cmd_fleet_key(args):
    """`datastash fleet-key` in a terminal: only the person's own typed line in their Claude Code session does create,
    list and revoke. XLI-697: two local steps an agent may run, which touch no key text and print none: `hold-off` lifts
    the made-here hold (this computer joins at its next session start); `forget` removes this computer's fleet key, its
    outgoing and incoming copies and the hold marker (never a revoke)."""
    if list(args or []) == ["hold-off"]:
        _drop(FLEET_MADE_FILE)
        print(FLEET_HOLD_OFF_LINE)
        return 0
    if list(args or []) == ["forget"]:
        for p in (FLEET_KEY_FILE, FLEET_OUT_FILE, FLEET_IN_FILE, FLEET_MADE_FILE, FLEET_IMPORTED_FILE):
            _drop(p)
        print(FLEET_FORGET_LINE)
        return 0
    print("datastash: type dds fleet-key create NAME, list or revoke NAME in your own Claude Code session; the "
          "plugin checks you typed it. Nothing was done.")
    return 2
