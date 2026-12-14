# XLI-536 P1 (component G): the receiver and safe save for a file an agent sends to the person's own computer.
# Plan: ops/plans/xli-536-plan-v3.md sections 2.6 and 3 (T3-T5), review 3 L3. A computer long-polls the device API for a
# file its person allowed; each file is saved in Desktop/datastash with no overwrite and no model turn.

FILES_PATH = "/api/v1/device"  # the device API base the receiver's paths hang from (computer login only)
FILES_POLL = "/files?wait=60"
FILES_STATE_FILE = "files-state.json"  # {"served": bool}: false while the server answers 404/403 (the feature is off)
FILES_SHOWN_FILE = "files-shown.json"  # the person lines waiting to be shown at the next prompt or turn end
FILES_LOCK_FILE = "files-receiver.lock"
FILES_FOLDER = "datastash"  # in the person's Desktop
FILES_ALLOWED = (".xlsx", ".csv", ".tsv", ".txt", ".json", ".md", ".pdf", ".png", ".jpg")
FILES_NAME_MAX = 120
FILES_SHOWN_MAX = 20
FILES_DEFAULT_AGENT = "Your AI"
FILES_ID_RE = re.compile(r"[A-Za-z0-9_\-]{1,64}")
FILES_RESERVED_RE = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", re.I)
# The person lines (DRAFT wording from the plan, section 5; the owner may change each one here).
FILES_SAVED_LINE = "{agent} put {name} in datastash on your Desktop."  # L4
FILES_REFUSED_TYPE_LINE = "Not saved: {name} is not a file type that datastash puts on your Desktop."  # L6
FILES_NO_DESKTOP_LINE = "Not saved: this computer has no Desktop folder datastash can use."  # L14


def clean_basename(name):
    """The base name of a delivered file's name, cleaned, or None when nothing safe is left. A path is cut to its last
    piece (/ or \\); control characters go; no leading . or ~; no ..; no trailing dots or spaces; no Windows reserved
    name; at most FILES_NAME_MAX characters (the extension is kept)."""
    if not isinstance(name, str):
        return None
    base = re.split(r"[/\\]", name)[-1]
    base = "".join(ch for ch in base if ch != "\x00" and unicodedata.category(ch) != "Cc")
    base = base.lstrip(".~ ")
    while ".." in base:
        base = base.replace("..", ".")
    base = base.rstrip(". ")
    if not base or FILES_RESERVED_RE.fullmatch(base):
        return None
    if len(base) > FILES_NAME_MAX:
        stem, ext = os.path.splitext(base)
        base = stem[:max(1, FILES_NAME_MAX - len(ext))].rstrip(". ") + ext
    return base or None


def _files_result(result, saved_name, line):
    return {"result": result, "saved_name": saved_name, "line": line}


def save_delivered_file(home, name, body):
    """Save body as a file of the cleaned name in HOME/Desktop/datastash and answer {result, saved_name, line}: result
    "saved", "refused_type" (the last extension, lower case, is not on the allow-list) or "failed" (no Desktop, or the
    folder is a symlink or not a folder). Never overwrites: a same name becomes "name (2).ext". Prints nothing."""
    base = clean_basename(name)
    shown = base or (re.split(r"[/\\]", name)[-1] if isinstance(name, str) else "") or "this file"
    if base is None or os.path.splitext(base)[1].lower() not in FILES_ALLOWED:
        return _files_result("refused_type", None, FILES_REFUSED_TYPE_LINE.format(name=shown))
    failed = _files_result("failed", None, FILES_NO_DESKTOP_LINE)
    desktop = os.path.join(str(home), "Desktop")
    folder = os.path.join(desktop, FILES_FOLDER)
    if not os.path.isdir(desktop):
        return failed
    try:
        st = os.lstat(folder)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return failed
    except FileNotFoundError:
        try:
            os.mkdir(folder, 0o700)
            st = os.lstat(folder)  # made just now: a swap for a link in between is refused too
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                return failed
        except OSError:
            return failed
    except OSError:
        return failed
    tmp = os.path.join(folder, f".{os.getpid()}-{secrets.token_hex(6)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        return failed
    try:
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            return failed
        stem, ext = os.path.splitext(base)
        for n in range(1, 1000):
            saved = base if n == 1 else f"{stem} ({n}){ext}"
            try:
                os.link(tmp, os.path.join(folder, saved))  # fails on any existing name, a link included
            except FileExistsError:
                continue
            except OSError:
                return failed
            try:
                os.chmod(os.path.join(folder, saved), 0o644)
            except OSError:
                pass
            return _files_result("saved", saved, "")
        return failed
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def acquire_files_lock(state_dir):
    """The one-receiver-per-computer lock: an open handle holding flock on state_dir/files-receiver.lock (O_NOFOLLOW),
    or None when another holder has it. handle.close() releases it."""
    if fcntl is None:
        return None
    try:
        fd = os.open(os.path.join(state_dir, FILES_LOCK_FILE), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return os.fdopen(fd, "w")


def _files_set_served(state_dir, served):
    path = os.path.join(state_dir, FILES_STATE_FILE)
    cur = read_json(path, None)
    if isinstance(cur, dict) and cur.get("served") is served:
        return
    write_private(path, json.dumps({"served": served}))


def _files_show_later(state_dir, line):
    """Keep a person line for the next prompt or turn end (the hooks that show it read files-shown.json)."""
    path = os.path.join(state_dir, FILES_SHOWN_FILE)
    cur = read_json(path, [])
    cur = [x for x in cur if isinstance(x, str)] if isinstance(cur, list) else []
    write_private(path, json.dumps((cur + [line])[-FILES_SHOWN_MAX:]))


def poll_once(http_get, state_dir, home=None, http_post=None, fails=None):
    """One long poll of GET /files?wait=60 and the saving of what it lists. http_get(path) -> (status, json or bytes);
    http_post(path, obj) -> (status, obj). Answers the seconds to wait before the next poll: a 404 or 403 (the feature
    is off for this account, on ANY poll) writes files-state.json {served: false} and waits BACKOFF_MAX; another
    failure backs off from BACKOFF_START (fails, a dict kept by the caller, counts them). Prints nothing."""
    fails = fails if fails is not None else {}
    home = HOME if home is None else home
    status, data = http_get(FILES_POLL)
    if status in (404, 403):
        _files_set_served(state_dir, False)
        fails["n"] = 0
        return BACKOFF_MAX
    if status != 200 or not isinstance(data, dict):
        fails["n"] = fails.get("n", 0) + 1
        return min(BACKOFF_START * 2 ** (fails["n"] - 1), BACKOFF_MAX)
    fails["n"] = 0
    _files_set_served(state_dir, True)
    items = data.get("deliveries")
    for item in items if isinstance(items, list) else []:
        did = item.get("id") if isinstance(item, dict) else None
        if not isinstance(did, str) or not FILES_ID_RE.fullmatch(did):
            continue
        st, body = http_get("/files/" + did)
        if st != 200 or not isinstance(body, (bytes, bytearray)):
            continue  # spent, gone or busy: nothing to save (a busy one is offered again by the next poll)
        r = save_delivered_file(home, item.get("name"), body)
        if http_post is not None:
            try:
                http_post("/files/" + did + "/receipt", {"result": r["result"], "saved_name": r["saved_name"]})
            except Exception:  # noqa: BLE001 — the saved file stays; the server just does not hear of it
                pass
        agent = item.get("agent") if isinstance(item.get("agent"), str) and item.get("agent") else FILES_DEFAULT_AGENT
        line = (FILES_SAVED_LINE.format(agent=agent, name=r["saved_name"]) if r["result"] == "saved" else r["line"])
        try:
            _files_show_later(state_dir, line)
        except OSError:
            pass
    return 1


def _files_request(method, path, tok, obj=None, timeout=70):
    """One call of the device API on the computer's login: (status, parsed json | bytes), or (0, {}) with no answer."""
    if os.environ.get("DATASTASH_NO_NETWORK") == "1":
        return 0, {}
    headers = {"Accept": "application/json" if path.startswith("/files?") or method == "POST" else "*/*",
               "User-Agent": USER_AGENT, "Authorization": "Bearer " + tok}
    if PLUGIN_VERSION:
        headers[VERSION_HEADER] = PLUGIN_VERSION
    data = None
    if obj is not None:
        data = json.dumps(obj).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(ORIGIN + FILES_PATH + path, data=data, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}
    if path.startswith("/files?") or method == "POST":
        try:
            return status, json.loads(raw.decode("utf-8", "replace") or "{}")
        except ValueError:
            return status, {}
    return status, raw


def files_receiver(state_dir, home):
    """The receiver's thread: one per computer (the lock), the listener's backoff, only while this computer is signed in."""
    fails = {}
    lock = None  # held for as long as this process lives
    while True:
        wait = BACKOFF_MAX
        try:
            if lock is None:
                ensure_dirs()
                lock = acquire_files_lock(state_dir)
            tok = login_token() if lock is not None else None
            if tok is not None:
                wait = poll_once(lambda p: _files_request("GET", p, tok, timeout=75), state_dir, home,
                                 lambda p, o: _files_request("POST", p, tok, o), fails)
        except Exception:  # noqa: BLE001 — a receiver never stops the listener
            fails["n"] = fails.get("n", 0) + 1
            wait = min(BACKOFF_START * 2 ** (fails["n"] - 1), BACKOFF_MAX)
        time.sleep(wait * random.uniform(0.8, 1.2))


def start_files_receiver(live):
    """The G door: start this computer's receiver thread (called beside start_outbox_sender). It saves files only while
    login_token() is not None; one receiver per computer by a lock; no wake, no stderr, no model turn."""
    if fcntl is None:
        return None
    t = threading.Thread(target=files_receiver, args=(STATE, HOME), daemon=True)
    t.start()
    return t
