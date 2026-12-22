# XLI-1290 (XLI-1259d): the listener runs the step of a process-tracking start note by itself. A note from datastash itself, in one
# exact form, makes the listener start `datastash pt-start --folder F [--after C] MESSAGE_ID` in the background (no model turn).
# That command reads the note again from the inbox, reads the start row, checks both, then runs `datastash step CARD STEP` once
# and marks the note handled. Anything else is left to the normal wake. A result that needs the agent is a wake line in a file
# under STATE (pt-wake-*.txt), which the listeners read at the top of each pass. Only ids, keys and fixed text are kept here.
PT_RECORD = "pt-start-"
PT_WAKE = "pt-wake-"
PT_SWEEP_SECONDS = 7 * 86400
PT_RESULT_MARGIN = 300  # seconds past a start's expiry before a run with no result is told to the agent
PT_MAX_PAGES = 10
PT_NO_RESULT_DEFAULT = 3600
_PT_L1 = re.compile(r"PT start: (\S.+)")
_PT_CARDS = re.compile(r"card: (XLI-\d+(?: XLI-\d+)*)")
_PT_STEP = re.compile(r"step: ([a-z][a-z0-9-]*)")
_PT_REPO = re.compile(r"repo: ([\w.-]+/[\w.-]+)")
_PT_SHA = re.compile(r"sha: ([0-9a-f]{40})")


def pt_start_of(item):
    """The parts of an inbox item that is exactly a PT start from datastash itself, else None. It must come from datastash with no
    sending agent, be an alert and still be new; its text is five lines in the one form and its key is built from them."""
    if not isinstance(item, dict):
        return None
    if item.get("from_kind") != "datastash" or item.get("from") != "datastash" or item.get("from_label_claimed") \
            or item.get("from_agent_id") or item.get("kind") != "alert" or item.get("status") != "new":
        return None
    text = item.get("message")
    if not isinstance(text, str):
        return None
    lines = text[:-1].split("\n") if text.endswith("\n") else text.split("\n")
    if len(lines) != 5:
        return None
    ms = [rx.fullmatch(line) for rx, line in zip((_PT_L1, _PT_CARDS, _PT_STEP, _PT_REPO, _PT_SHA), lines)]
    if not all(ms):
        return None
    key, cards, step, repo, sha_ = (m.group(1) for m in ms)
    cards = cards.split(" ")
    m = re.fullmatch(re.escape(repo) + r"#(\d+) / start / (.+) @ " + sha_, key)
    if m is None:
        return None
    if step == "close":
        if len(cards) != 1 or m.group(2) != f"close / {cards[0]}":
            return None
    elif m.group(2) != step:
        return None
    return {"key": key, "cards": cards, "card": cards[0], "step": step, "repo": repo, "pr": int(m.group(1)), "sha": sha_}


def _pt_wake(line):
    ensure_dirs()
    name = PT_WAKE + hashlib.sha256(f"{line}{time.time()}{os.urandom(4).hex()}".encode()).hexdigest()[:16] + ".txt"
    write_private(os.path.join(STATE, name), line + "\n")


def pt_wake_take():
    """The wake lines the background runs left, joined (the files are removed); None when there are none."""
    try:
        names = sorted(n for n in os.listdir(STATE) if n.startswith(PT_WAKE) and n.endswith(".txt"))
    except OSError:
        return None
    out = []
    for n in names:
        p = os.path.join(STATE, n)
        try:
            with open(p) as f:
                text = f.read().strip()
            os.unlink(p)
        except OSError:
            continue  # another listener took it
        if text:
            out.append(text)
    return "\n".join(out) or None


def _pt_record_path(key):
    return os.path.join(STATE, PT_RECORD + hashlib.sha256(key.encode()).hexdigest()[:16] + ".json")


def _pt_take_record(key, mid):
    """Make the once-record for a start key. False when it is there already (nothing runs then)."""
    ensure_dirs()
    try:
        fd = os.open(_pt_record_path(key), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        json.dump({"key": key, "id": str(mid), "started": time.time(), "expires": None, "exit": None}, f)
    return True


def _pt_record_set(key, **kw):
    path = _pt_record_path(key)
    rec = read_json(path, {})
    rec.update(kw)
    write_private(path, json.dumps(rec))


def pt_start_check():
    """At a listener's start: records past 7 days go; a record with no result well past its expiry is told once to the agent."""
    now, told = time.time(), []
    try:
        names = [n for n in os.listdir(STATE) if n.startswith(PT_RECORD) and n.endswith(".json")]
    except OSError:
        return told
    for n in names:
        p = os.path.join(STATE, n)
        rec = read_json(p, None)
        if not isinstance(rec, dict) or not isinstance(rec.get("started"), (int, float)):
            continue
        if now - rec["started"] > PT_SWEEP_SECONDS:
            try:
                os.unlink(p)
            except OSError:
                pass
            continue
        if rec.get("exit") is None and not rec.get("reported") and isinstance(rec.get("key"), str):
            exp = rec.get("expires") if isinstance(rec.get("expires"), (int, float)) else rec["started"] + PT_NO_RESULT_DEFAULT
            if now > exp + PT_RESULT_MARGIN:
                _pt_record_set(rec["key"], reported=True)
                line = f"PT start not run: {rec['key']} (no result)"
                _pt_wake(line)
                told.append(line)
    return told


def _pt_find(agent, key, after, mid):
    """The inbox item with this message id, read from `after` on (at most PT_MAX_PAGES pages), or None."""
    cursor = after
    for _ in range(PT_MAX_PAGES):
        items, nxt, more = fetch_page(agent, key, cursor, 0)
        for it in items:
            if isinstance(it, dict) and str(it.get("message_id")) == mid:
                return it
        if not more:
            return None
        cursor = nxt
    return None


def _pt_folder(here, repo):
    """The folder to run in: `here` or a direct child of it (the folder named for the repo first, then by name) whose git top
    level is inside `here` and has a remote that ends in the repo."""
    real = os.path.realpath(here)
    try:
        kids = sorted(n for n in os.listdir(real) if os.path.isdir(os.path.join(real, n)) and not n.startswith("."))
    except OSError:
        kids = []
    base = repo.split("/", 1)[1]
    kids.sort(key=lambda n: (n != base,))
    for d in [real] + [os.path.join(real, n) for n in kids]:
        top = _git(d, "rev-parse", "--show-toplevel")
        if not top or not os.path.isdir(top):
            continue
        rt = os.path.realpath(top)
        if not (rt == real or rt.startswith(real.rstrip(os.sep) + os.sep)):
            continue
        for line in _git(top, "remote", "-v").splitlines():
            url = line.split()[1] if len(line.split()) > 1 else ""
            url = url[:-4] if url.endswith(".git") else url
            if url.endswith("/" + repo) or url.endswith(":" + repo):
                return top
    return None


def _pt_epoch(iso):
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", iso) if isinstance(iso, str) else None
    if m is None:
        return None
    try:
        return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")) + float(m.group(2) or 0)
    except (ValueError, OverflowError):
        return None


def _pt_row_reason(cells, pt):
    """None when the start row allows a run; else the fixed reason it does not (or "expired")."""
    if not isinstance(cells, dict):
        return "no start row"
    cards = cells.get("cards")
    cards = cards.replace(",", " ").split() if isinstance(cards, str) else cards if isinstance(cards, list) else []
    if cells.get("result") != "started" or cells.get("step") != "start":
        return "start not open"
    if cells.get("code"):
        return "already claimed"
    if cells.get("for_step") != pt["step"] or cells.get("sha") != pt["sha"] or cells.get("repo") != pt["repo"] \
            or pt["card"] not in cards:
        return "start row differs from the note"
    exp = _pt_epoch(cells.get("expires"))
    if exp is None:
        return "no expiry"
    return "expired" if exp <= time.time() else None


def cmd_pt_start(args):
    """`datastash pt-start --folder F [--after C] MESSAGE_ID` (XLI-1290): see the top of this part. 0 ran and handled, 1 not run,
    2 ran and failed, 4 usage. It never prints a note's text or a key."""
    args, folder, after, ids = list(args), None, None, []
    while args:
        a = args.pop(0)
        if a == "--folder" and args:
            folder = args.pop(0)
        elif a == "--after" and args:
            after = args.pop(0)
        elif re.fullmatch(r"\d{1,18}", a):
            ids.append(a)
        else:
            print("usage: datastash pt-start --folder FOLDER [--after CURSOR] MESSAGE_ID")
            return 4
    if not folder or len(ids) != 1:
        print("usage: datastash pt-start --folder FOLDER [--after CURSOR] MESSAGE_ID")
        return 4
    mid = ids[0]

    def not_run(why, key=None):
        _pt_wake(f"PT start not run: {key or 'message ' + mid} ({why})")
        return 1
    try:
        ensure_dirs()
        agent, here = _agent_here(["--folder", folder])
        if agent is None:
            agent = dds_folder_agent(here)
    except GoneError:
        return 1
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return not_run("no agent here")
    if agent is None or is_person(agent) or agent.get("via"):
        return not_run("no agent here")
    cred = dds_key(agent)
    if not cred:
        return not_run("no key")
    try:
        item = _pt_find(agent, cred, after, mid)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return not_run("dds unreachable")
    if item is None:
        return not_run("not found")
    if item.get("status") != "new":
        return 1  # read or handled already: the normal wake path has it
    pt = pt_start_of(item)
    if pt is None:
        return not_run("not a PT start")
    key = pt["key"]
    if not _pt_take_record(key, mid):
        return 1  # a restart, a resume or a second delivery: it ran or runs already

    def end(code, line=None):
        _pt_record_set(key, exit=code)
        if line:
            _pt_wake(line)
        return code
    q = urllib.parse.urlencode({"workbook_id": agent["workbook_id"], "tab": STEPCMD_TAB, "key": key}, quote_via=urllib.parse.quote)
    cells = None
    try:
        cells = api_json("GET", ROWS_PATH + "/key?" + q, cred, timeout=20).get("cells")
    except ApiError as e:
        if e.status != 404:
            return end(1, f"PT start not run: {key} (dds unreachable)")
    except (ValueError, AttributeError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return end(1, f"PT start not run: {key} (dds unreachable)")
    why = _pt_row_reason(cells, pt)
    if why == "expired":
        return end(1, f"PT start expired: {key}")
    if why:
        return end(1, f"PT start not run: {key} ({why})")
    exp = _pt_epoch(cells.get("expires"))
    _pt_record_set(key, expires=exp)
    top = _pt_folder(here, pt["repo"])
    if top is None:
        return end(1, f"PT start not run: {key} (no folder for {pt['repo']})")
    old = os.getcwd()
    try:
        os.chdir(top)
        rc = cmd_step([pt["card"], pt["step"]], pt={"agent": agent, "here": here, "sha": pt["sha"]})
    finally:
        try:
            os.chdir(old)
        except OSError:
            pass
    if rc != 0:
        return end(rc, f"PT start ran, exit {rc}: {key}" if rc in (2, 5) else f"PT start not run: {key} (the step was not cleared)")
    try:
        api_json("POST", "/api/v1/agent/inbox/mark", cred, timeout=20,
                 body={"workbook_id": agent["workbook_id"], "message_ids": [int(mid)], "status": "handled"})
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return end(0, f"PT start ran, exit 0: {key}")
    return end(0)


def pt_dispatch(agent, items, cursor_before, here):
    """After a page is applied: each new item that is exactly a PT start gets a background `pt-start` and is marked told (no
    wake time, so the wake pacing is untouched); the normal wake never fires for it. Only a plain agent listener does this."""
    if not here or is_person(agent) or agent.get("via"):
        return []
    sent = []
    for it in items:
        if pt_start_of(it) is None or it.get("message_id") is None:
            continue
        mid = str(it["message_id"])
        argv = [sys.executable, os.path.realpath(__file__), "pt-start", "--folder", here]
        if cursor_before is not None:
            argv += ["--after", str(cursor_before)]
        argv.append(mid)
        try:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True)
        except (OSError, ValueError):
            continue
        sent.append(mid)
    if sent:
        announce_ids(agent, sent)
    return sent
