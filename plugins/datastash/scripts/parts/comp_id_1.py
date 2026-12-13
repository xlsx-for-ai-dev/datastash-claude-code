# XLI-963 6a: identity() (in the main file, beside the session pin: it reads a key, and key code stays there) answers
# "who is this call" for the in-session callers (the commands and hooks a Claude Code session runs), pinned once per
# session in its one start record. Its words, its refusal and its pin write are here. The plugin's own detached jobs
# (outbox_send, cmd_status_send, the status refresher) never call it: they keep today's path (6c).
NO_FOLDER_LINE = ("Not done: datastash does not know which folder this call is for. Run it with --folder PATH (or set "
                  "DATASTASH_FOLDER), or from a folder where a datastash session has run. Nothing was sent.")
FOLDER_FLAG_LINE = "--folder must be an existing folder; nothing was sent."
PIN_UNWRITABLE = "pin not saved; this session goes on unpinned"
ID_MODES = ("folder", "key")


class NoFolder(NoStartFolder):
    """C2: a detached call in folder mode with no folder named and a cwd no datastash session ran in (or a --folder that
    is no folder): refused here, nothing sent, exit 1."""

    def __init__(self, line=NO_FOLDER_LINE):  # noqa: NoStartFolder's own line is not this one
        ApiError.__init__(self, 403, {"error": "no_folder", "message": line})


class Identity:
    """identity()'s answer: mode, slug, folder, sid, call (what http() takes), agent (key mode only). No agent_id."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def _pin_mode(sid, mode, slug):
    """Adds mode and slug to session sid's one start record, kept otherwise as written: the first mode wins."""
    path = session_start_path(sid)
    rec = read_json(path, None)
    if not isinstance(rec, dict) or rec.get("mode") in ID_MODES and (rec["mode"] != mode or isinstance(rec.get("slug"), str)):
        return
    try:
        write_private(path, json.dumps(dict(rec, mode=mode, slug=slug)))
    except (OSError, GoneError):
        log(slug, f"pin_unwritable sid={sid[:8]}: {PIN_UNWRITABLE}")


def identity_agent(inp=None, me=None):
    """identity()'s keyed agent for a hook or a lookup that sends nothing (never refused), else None: folder mode has
    none."""
    idn = identity(me=me, inp=inp, lookup=True)
    return idn.agent if idn is not None else None
