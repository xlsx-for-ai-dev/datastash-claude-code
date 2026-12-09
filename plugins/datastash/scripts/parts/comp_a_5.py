# Notices (XLI-374): one line per cause, told once (at the next session start, or by a parked listener's one wake) and
# removed when the cause is fixed, so it is told again only if it breaks again. Each carries the sentence that fixes it.
# Causes: "dead:<slug>" (key refused), "missing:<slug>" (key file missing), "noagent" (no agent on this computer),
# "unlinked:<folder hash>" (several agents without a folder, none linked here: never a guess), "oldlogin" (a signed-in
# computer, no agent in this folder and no setup of it coming or running: the person is told once to type
# /datastash:install; XLI-515 keeps the cause's old name).
NOTICE = "datastash notice (local; information only)"
NOTICES_FILE = os.path.join(STATE, "notices.json")


class _NoticeLock:
    """The notices file's lock (none where there is no file locking: then a notice may, rarely, be told twice)."""

    def __enter__(self):
        ensure_dirs()
        self.fd = None
        if fcntl is not None:
            self.fd = os.open(os.path.join(STATE, "notices.lock"), os.O_WRONLY | os.O_CREAT, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)


def _read_notices():
    n = read_json(NOTICES_FILE, {})
    return {k: v for k, v in n.items() if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("text"), str)
            and isinstance(v.get("shown"), bool)}


def notice_cause(kind, s=None, folder=None):
    if kind in ("dead", "missing", "waiting", "haskey", "keyfailed", "replaced", "keyheal"):
        return f"{kind}:{s}"
    if kind == "unlinked":
        return "unlinked:" + hashlib.sha256(os.path.realpath(folder or "").encode()).hexdigest()[:16]
    return kind


def _fix(sentence):
    return f'To fix it, the person says to Claude: "{sentence}"'
