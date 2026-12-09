# CLAUDE_CODE_ENTRYPOINT values where the session-start hook shows the person the device link and the placeholder
# was proven on a real Claude Code (2.1.329/2.1.330, terminal). Every other host (Claude desktop app, Cowork, IDEs,
# SDK and `claude -p` runs) keeps the 0.1.x behaviour, so its own Connect / Authenticate door is never removed.
DEVICE_HOSTS = ("cli",)


def _signin_file():
    return os.path.join(CONF, "signin-mode.json")


def _signin_lock_file():
    return os.path.join(CONF, "signin-mode.lock")


def _installed_before():
    """This plugin ran on this computer before its first 0.2.0 run (its folder holds anything but this record)."""
    try:
        names = os.listdir(CONF)
    except OSError:
        return False
    mine = {os.path.basename(_signin_file()), os.path.basename(_signin_lock_file()), os.path.basename(STATE)}
    if any(n not in mine and not n.startswith(os.path.basename(_signin_file()) + ".") for n in names):
        return True
    try:
        return bool(os.listdir(STATE))
    except OSError:
        return False
