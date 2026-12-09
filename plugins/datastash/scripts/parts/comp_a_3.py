def _sets_up_here(project, me=None):
    """XLI-504 r2 (L1): True only where the plugin really sets an agent up by itself. XLI-585: the plugin no longer sets
    a folder up by itself, so never."""
    return False


def _is_home(here):
    """XLI-504: the home folder itself (never "/" and never a folder under it)."""
    home = os.path.realpath(HOME)
    return bool(here) and home != "/" and os.path.realpath(here) == home


def desktop_login():
    """XLI-504 r2: this login looks like a person's own computer: macOS or Windows, or a graphical desktop session
    (DISPLAY, WAYLAND_DISPLAY, or XDG_SESSION_TYPE x11/wayland/mir). A fleet box's agent login (a dedicated OS user on a
    Linux server, reached over ssh or run by a service) has none of these."""
    if sys.platform == "darwin" or sys.platform.startswith(("win", "cygwin", "msys")):
        return True
    if os.environ.get("DISPLAY", "").strip() or os.environ.get("WAYLAND_DISPLAY", "").strip():
        return True
    return os.environ.get("XDG_SESSION_TYPE", "").strip().lower() in ("x11", "wayland", "mir")


def _has_folder(a):
    return bool([p for p in (a.get("projects") or []) if isinstance(p, str) and p])
