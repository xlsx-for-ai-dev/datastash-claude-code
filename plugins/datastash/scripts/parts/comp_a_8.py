def linkable(here):
    """A folder an agent may be set up for and linked to: never the home folder, "/", the person's "datastash main" (or
    inside it), or the datastash folder itself."""
    if not here:
        return False
    rp = os.path.realpath(here)
    if rp in ("/", os.path.realpath(HOME)) or main_root(rp) is not None:
        return False
    if WORKTREE_DIR_RE.fullmatch(rp) or worktree_parent(rp) is not None:
        return False  # XLI-509 D4: a worktree is its parent repo's folder, never linked by itself
    return not _within(rp, os.path.realpath(CONF))


def _transcript_cwd(path):
    """The cwd Claude Code recorded in a transcript (its first lines), or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(256 * 1024)
    except OSError:
        return None
    for line in head.decode("utf-8", "replace").splitlines()[:200]:
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict) and isinstance(v.get("cwd"), str) and v["cwd"].startswith("/"):
            return v["cwd"]
    return None


def known_folders():
    """XLI-328: every folder Claude Code was used in on this computer (any age), for the person's "add <folder>"."""
    return recent_folders(days=None)


def recent_folders(now=None, days=RECENT_DAYS):
    """The folders Claude Code was used in during the last RECENT_DAYS days on this computer, newest first, read from its
    own transcript folders (<CLAUDE_DIR>/projects/<folder>/<session>.jsonl): existing folders of this user only, never
    the home folder, "/" or "datastash main" (linkable)."""
    now = time.time() if now is None else now
    root = os.path.join(CLAUDE_DIR, "projects")
    found = {}
    try:
        dirs = os.listdir(root)
    except OSError:
        return []
    for d in dirs:
        pd = os.path.join(root, d)
        try:
            files = [os.path.join(pd, n) for n in os.listdir(pd) if n.endswith(".jsonl")]
        except OSError:
            continue
        recent = []
        for f in files:
            try:
                st = os.lstat(f)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and (days is None or now - st.st_mtime <= days * 86400):
                recent.append((st.st_mtime, f))
        for mtime, f in sorted(recent, reverse=True):
            cwd = _transcript_cwd(f)
            if cwd is None:
                continue
            rp = os.path.realpath(cwd)
            try:
                st = os.stat(rp)
            except OSError:
                break
            if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and linkable(rp):
                found[rp] = max(found.get(rp, 0), mtime)
            break
    return [p for p, _ in sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))]
