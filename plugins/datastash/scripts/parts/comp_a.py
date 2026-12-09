def _within(here, root):
    return here == root or here.startswith(root.rstrip("/") + "/")


def _main_default():
    """The configured "datastash main" path, parents resolved but not a link in its own name (a link named "datastash
    main" never makes the folder it points at the person's)."""
    return os.path.join(os.path.realpath(os.path.dirname(MAIN_DIR.rstrip("/")) or "/"), os.path.basename(MAIN_DIR.rstrip("/")))


def _marker_token(d):
    """The token in d's marker file, or None (read without following a link, private regular file of this user only)."""
    try:
        fd = os.open(os.path.join(d, MAIN_MARKER), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        if not stat_ok(os.fstat(fd)):
            return None
        return os.read(fd, 256).decode("ascii", "replace").strip() or None
    except OSError:
        return None
    finally:
        os.close(fd)


def main_root(project_dir):
    """The real path of the "datastash main" folder that project_dir (real path) is or is inside, else None. That folder
    is the configured one, the one recorded when it was made, or any folder holding the marker file whose token
    matches the private record (so a moved or renamed main folder is still the person's, and a copied marker is not)."""
    if not project_dir:
        return None
    here = os.path.realpath(project_dir)
    rec = read_json(MAIN_CONF, {})
    roots = [_main_default()]
    if isinstance(rec.get("dir"), str) and rec["dir"].startswith("/"):
        roots.append(os.path.realpath(rec["dir"]))
    for r in roots:
        if _within(here, r):
            return r
    tok = rec.get("token")
    if isinstance(tok, str) and tok:
        d = here
        while True:
            t = _marker_token(d)
            if t is not None and secrets.compare_digest(t, tok):
                return d
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    return None


def _person_conf():
    """The person's own session config when the watch is set up on this machine, else None."""
    c = read_json(conf_path(PERSON_SLUG), None)
    if not c or not c.get("workbook_id"):
        return None
    c["slug"] = PERSON_SLUG
    c["name"] = "datastash main"
    return c
