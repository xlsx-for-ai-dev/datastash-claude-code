SETUP_IN_FLIGHT_SECONDS = 600  # XLI-515 C: a background setup started this recently still counts as running


def setup_in_flight(here):
    """XLI-515 C: a setup of this folder's agent runs now: the session start's background setup started in the last
    SETUP_IN_FLIGHT_SECONDS and the folder has no keyed agent yet, another process holds the folder's setup lock, or a
    typed sign-in or install step is being checked (its busy mark). Local files only."""
    if not here:
        return False
    try:
        mark = read_json(_auto_mark_path(here), {})
        if isinstance(mark, dict) and mark.get("state") == "fleet" and _num_ok(mark.get("at")) \
                and 0 <= time.time() - mark["at"] < SETUP_IN_FLIGHT_SECONDS and _keyed_here(here) is None:
            return True
        lk = _FolderSetupLock(here).path
        if fcntl is not None and os.path.exists(lk):
            fd = os.open(lk, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                return True
            finally:
                os.close(fd)
        for f in os.listdir(STATE):
            if re.fullmatch(r"login-step-" + SID_RE + r"\.busy", f) \
                    and time.time() - os.stat(os.path.join(STATE, f)).st_mtime < SETUP_IN_FLIGHT_SECONDS:
                return True
    except (OSError, ValueError):
        return False
    return False


SYSTEM_ROOTS = ("/etc", "/usr", "/opt", "/var", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/proc", "/sys",
                "/dev", "/run", "/boot", "/root", "/snap", "/private/tmp", "/private/var", "/System", "/Library",
                "/Applications")  # XLI-419 exposure #15: /Volumes (macOS drives) is no system folder


def _temp_roots():
    """The temporary folders of this computer: /tmp, /var/tmp, the OS temp folder and $TMPDIR (macOS's too)."""
    got = ["/tmp", "/var/tmp", "/private/tmp", "/private/var/folders", tempfile.gettempdir(),
           os.environ.get("TMPDIR", "")]
    return [g for g in got if g]


def _roots_real(roots):
    out = set()
    for r in roots:
        out.update((r.rstrip("/") or "/", os.path.realpath(r)))
    return out


def temp_or_system(here):
    """1.0.21 (M1): a temp folder or a system folder, or inside one (links resolved first). Self-setup never registers
    an agent there. A sandboxed home (the home folder itself inside a temp folder, as in a test computer) keeps its own
    subfolders. XLI-419 exposure #15: a subfolder of the real home is never a system folder, wherever that home is
    (root's /root, Fedora's /var/home/NAME); the home folder itself is still refused (linkable)."""
    rp = os.path.realpath(here)
    temps = _roots_real(_temp_roots())
    home = os.path.realpath(HOME)
    if rp != home and home != "/" and _within(rp, home):
        if any(_within(home, t) for t in temps):
            return False
        return any(_within(rp, t) for t in temps)  # only a temp folder inside the home is refused
    return any(_within(rp, r) for r in temps | _roots_real(SYSTEM_ROOTS))


# XLI-509 D4 (owner's account, 11-29): eight agents "wt-XXXX" were made in 50 minutes on one computer's login, one per
# short-lived worktree folder a session ran in (1.0.63's new-folder setup took each as a new project). A worktree is
# never a project of its own: a git worktree (its ".git" is a file naming <repo>/.git/worktrees/NAME) or a Claude Code
# worktree (<repo>/.claude/worktrees/NAME) is the parent repo's folder for datastash, and a temp folder is no one's.
WORKTREE_DIR_RE = re.compile(r"(/.+?)/\.claude/worktrees/[^/]+(?:/.*)?")


def worktree_parent(here):
    """XLI-509 D4: the parent repo's folder of the worktree `here` is in (a git worktree, or .claude/worktrees/NAME),
    else None (a main checkout, a submodule, a bare repo's worktree, no git, or anything it can't read)."""
    return worktree_split(here)[1]


def worktree_split(here):
    """XLI-509: (the worktree's own top folder, its parent repo's folder) for a folder in a worktree, else (None, None)."""
    if not isinstance(here, str) or not here:
        return None, None
    try:
        rp = os.path.realpath(here)
    except (OSError, ValueError):
        return None, None
    m = WORKTREE_DIR_RE.fullmatch(rp)
    if m and os.path.isdir(m.group(1)):
        top = re.match(r"(.+?/\.claude/worktrees/[^/]+)", rp)
        return (top.group(1) if top else rp), m.group(1)
    d = rp
    for _ in range(64):
        g = os.path.join(d, ".git")
        try:
            if os.path.isdir(g):
                return None, None  # a main checkout
            if os.path.isfile(g):
                with open(g, encoding="utf-8", errors="replace") as f:
                    mm = re.match(r"gitdir:\s*(\S.*?)\s*$", f.read(4096).strip())
                if not mm:
                    return None, None
                gd = mm.group(1)
                gd = os.path.realpath(gd if os.path.isabs(gd) else os.path.join(d, gd))
                if os.path.basename(os.path.dirname(gd)) != "worktrees":
                    return None, None  # a submodule (.git/modules/NAME), never a worktree
                try:
                    with open(os.path.join(gd, "commondir"), encoding="utf-8", errors="replace") as f:
                        c = f.read(4096).strip() or "../.."
                except OSError:
                    c = "../.."
                c = os.path.realpath(c if os.path.isabs(c) else os.path.join(gd, c))
                parent = os.path.dirname(c) if os.path.basename(c) == ".git" else None
                return (d, parent) if parent and parent != d and os.path.isdir(parent) else (None, None)
        except OSError:
            return None, None
        up = os.path.dirname(d)
        if up == d:
            return None, None
        d = up
    return None, None


def throwaway_folder(here):
    """XLI-509 D4: a folder that never has an agent of its own: a temp or system folder, or a worktree (git or Claude
    Code's), in or under it."""
    if not here:
        return False
    try:
        return temp_or_system(here) or worktree_parent(here) is not None \
            or WORKTREE_DIR_RE.fullmatch(os.path.realpath(here)) is not None
    except (OSError, ValueError):
        return True  # can't tell: never an agent of its own
