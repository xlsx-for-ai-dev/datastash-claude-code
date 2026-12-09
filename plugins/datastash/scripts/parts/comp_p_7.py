# Owner rule "setup finishes itself": an install from before 1.0.17 (or one whose auto-update is simply off by default)
# gets datastash's own marketplace auto-update at the next session start, with no person step and no /datastash:install.
# The same files, the same one value and the same record as the 1.0.17 install step (set_marketplace_autoupdate), so
# the uninstall of the last agent puts back exactly what was changed. Never the folder-only fallback: a session start
# writes nothing into a project folder. The person's own choice wins: an autoUpdate false on the datastash entry is only
# ever written by the person (the /plugin Marketplaces toggle, or their own settings; datastash itself writes false only
# when it puts the person's own earlier false back), so it stays off; the settings that turn Claude Code's updates off
# (DISABLE_UPDATES and the rest) stay off too. Only while this computer has an agent: after the uninstall of the last
# one, nothing is turned back on. When the setting can't be saved (the settings folder or file belongs to another user,
# or is read-only), nothing is changed, never an owner or mode, and the agent gets one plain line saying exactly that and
# who can fix it. doctor shows the state and why.
AUTOUPDATE_SELF_NOTE = "datastash note (auto-update)"
AUTOUPDATE_SELF_ON_AI = (f"{AUTOUPDATE_SELF_NOTE}: auto-update for datastash was off, so the plugin turned it on by "
                         "itself; nothing to type.")
AUTOUPDATE_BLOCKED_AI = (AUTOUPDATE_SELF_NOTE + ": auto-update for datastash is off and can't be saved: {why}. Tell the "
                         "person that in one plain line. Never ask them to type /datastash:install for it, and never "
                         "change the owner or mode of that folder or file yourself.")


def _au_unwritable(path):
    """The file or folder that stops writing path (it, then its folder), or None when both are writable."""
    real = os.path.realpath(path)
    for p in (real, os.path.dirname(real)):
        if os.path.exists(p) and not os.access(p, os.W_OK):
            return p
    return None


def autoupdate_blocked_why(p):
    """The plain reason a settings path can't be written, and who can fix it."""
    what = "settings folder" if os.path.isdir(p) else "settings file"
    try:
        uid = os.stat(p).st_uid
    except OSError:
        uid = os.geteuid()
    if uid != os.geteuid():
        return f"your {what} ({_tilde(p)}) belongs to {_owner(uid)}; ask the box admin to give it back"
    return f"your {what} ({_tilde(p)}) is read-only; ask the box admin to make it writable"


def autoupdate_state():
    """(state, why) of datastash's marketplace auto-update, read only: "missing" (no datastash marketplace here), "env"
    (this computer's settings turn updates off), "on", "person" (the person turned it off), "blocked" (off, and no file
    that holds it can be written; why says which and who can fix it) or "off" (off by default; the plugin can turn it
    on)."""
    cur = marketplace_autoupdate()
    if cur is None:
        return "missing", None
    if autoupdate_env_off():
        return "env", None
    if cur is True:
        return "on", None
    entries = [(p, k, _entry(p, k)) for p, k in _autoupdate_files()]
    if any(e is not None and e.get("autoUpdate") is False for _, _, e in entries):
        return "person", None
    stuck = [_au_unwritable(p) for p, _, e in entries if e is not None]
    if stuck and all(stuck):
        return "blocked", autoupdate_blocked_why(stuck[0])
    return "off", None
