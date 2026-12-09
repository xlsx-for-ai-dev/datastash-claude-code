# Owner 11-29 ("it's kinda a mess"): the agents a computer made by mistake go, on that computer, with no person step,
# the same safe way as XLI-504's spares: each on its own key (datastash switches it off and keeps its rows), its local
# files moved to the datastash trash, only under its own listener lock (never while a session listens as it), never
# another computer's agent (its config, id and key must be here), and this computer's login always stays. Junk is:
# - "home": on a person's own computer (desktop_login), an agent of the home folder (no folder of its own, installed
#   in this home or named as this computer's user, with or without -N): the home folder is the person's own session;
# - "worktree": every folder it has is a worktree, a temp folder or gone, and datastash shows nothing it ever did but
#   its own start-up presence (no status, no sent message, no other event);
# - XLI-504's unused "-N" spares of every agent here (drop_spares).
JUNK_EVERY = 3600  # at most one sweep an hour per computer (the session start's background pass)


def _junk_mark_path():
    return os.path.join(STATE, "junk-sweep.json")


def ssh_login():
    """XLI-509 r2 (H2): this login came in over ssh (SSH_CONNECTION, SSH_CLIENT or SSH_TTY set; a tmux started from it
    keeps them). Its DISPLAY is a forwarded one (ssh -X), never the person's own desktop."""
    return any(os.environ.get(k, "").strip() for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"))


def person_desktop():
    """XLI-509 r2 (H2): the stricter "person's own computer" for a destructive step: a desktop login (desktop_login)
    that did not come in over ssh. A fleet box reached with ssh -X (DISPLAY=localhost:10.0) is never one."""
    return desktop_login() and not ssh_login()


def _home_agent_on_desktop(b):
    if not person_desktop() or _has_folder(b):
        return False
    at = b.get("home")
    if isinstance(at, str) and at:
        return os.path.realpath(at) == os.path.realpath(HOME)
    try:
        u = slug(user_name()) if user_name() else None
    except SystemExit:
        return False
    return bool(u) and re.fullmatch(re.escape(u) + r"(-\d{1,4})?", b.get("slug") or "") is not None


MEDIA_ROOTS = ("/Volumes", "/media", "/mnt", "/run/media", "/net", "/Network", "/cygdrive")


def folder_gone(p):
    """XLI-509 r2 (L2): True only when the folder is surely gone: it does not exist, and the nearest folder above it
    that exists can be read and is on no removable or network drive's root (/Volumes, /media, /mnt ...). A folder on
    an unmounted drive (its drive's folder missing, or an empty mount point) is unknown: False, so it is never removed."""
    try:
        rp = os.path.abspath(p)
        if os.path.lexists(rp):
            return False
        up = os.path.dirname(rp)
        while up and not os.path.lexists(up):
            nxt = os.path.dirname(up)
            if nxt == up:
                return False
            up = nxt
        if not up or up == os.path.dirname(up) or not os.path.isdir(up):
            return False  # nothing of its path is left but the root (a drive's whole folder is missing): can't tell
        if not os.listdir(up):
            return False  # an empty folder: likely a mount point with its drive not mounted
        if any(_within(x, r) for x in (rp, os.path.realpath(up)) for r in MEDIA_ROOTS):
            return False
        return True
    except (OSError, ValueError):
        return False


def _throwaway_agent(b):
    ps = [p for p in b.get("projects") or [] if isinstance(p, str) and p]
    return bool(ps) and all(folder_gone(p) or (os.path.isdir(p) and throwaway_folder(p)) for p in ps)
