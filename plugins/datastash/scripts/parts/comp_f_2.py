def fleet_key_save(path, key):
    """XLI-697: save the fleet key at path (mode 600, folder 700), atomically, never over a file already there: a temp
    file in the same folder, then a hard link to the name (fails if the name exists). True when saved. Never logged."""
    tmp = None
    try:
        d = os.path.dirname(path)
        if os.path.normpath(d) == os.path.normpath(CONF):
            ensure_dirs()
        else:
            os.makedirs(d, mode=0o700, exist_ok=True)
            st = os.lstat(d)
            if not stat.S_ISDIR(st.st_mode) or (hasattr(os, "getuid") and st.st_uid != os.getuid()):
                return False
            os.chmod(d, 0o700)
        tmp = os.path.join(d, f".fleet.key.{os.getpid()}.{secrets.token_hex(6)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.fchmod(fd, 0o600)  # whatever the umask
            os.write(fd, (key + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.link(tmp, path)
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            _drop(tmp)


def fleet_made_here(key):
    """XLI-697: True when this computer made this key (its made-here marker names the key's hash): it waits."""
    rec = read_json(FLEET_MADE_FILE, {})
    return isinstance(rec, dict) and rec.get("k") == hashlib.sha256(key.encode()).hexdigest()[:16]


def fleet_login():
    """The fleet name when this computer's login joined with a fleet key, else None."""
    if not login_present():
        return None
    rec = read_json(FLEET_LOGIN_FILE, {})
    f = rec.get("fleet") if isinstance(rec, dict) else None
    return f if isinstance(f, str) and re.fullmatch(FLEET_NAME_RE, f) else None


_FLEET_SAID = threading.local()  # XLI-715: this join's one line (per join call, per thread)
