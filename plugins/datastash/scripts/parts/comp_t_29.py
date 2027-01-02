# XLI-1207 (XLI-1183d1): `dds step CARD STEP [--pr N] [--sha SHA] [--repo R]` and `dds step --ping`. The wrapper asks dds to clear the step,
# writes a private STEPCMD record before it runs the cleared argv (shell off, in the folder's git top level), posts the fact
# (post contract PC of ops/plans/xli-1183-plan.md) and drops the record once the fact is accepted. Exit codes: 0 ok, 1 refused, 2 ran
# and failed, 3 unreachable and nothing ran, 4 usage, 5 it ran but is not recorded (the record is kept for the replay).
# XLI-1208 (XLI-1183d1b): the replay. `dds step --replay` and every `dds step` that reaches dds post the kept records first, oldest
# first; a code_spent answer drops a record, any other refusal keeps it. Exits of --replay: 0 none left, 5 some kept, 3 unreachable.
# XLI-1209 (XLI-1183d2): `dds step CARD STEP --said "COMMAND"` runs COMMAND (shlex split, shell off, git top level), makes no clear call,
# never counts as a step, and posts a said row (hashes only). Exit 0 / 2 as d1, 5 when the post failed (record kept, replayed as a said row).
# Only hashes, ids and counts leave the computer: never the command text or its output. step_gate and dogfood_on are never called.
import calendar
import codecs
import shlex

STEPCMD_CLEAR_PATH = "/api/v1/agent/job/clear"
STEPCMD_TAB = "Job facts"
STEPCMD_RECORD = "stepcmd-run-"
STEPCMD_CODE_ENV = "DATASTASH_STEP_CODE"
STEPCMD_PING_TIMEOUT = 2
STEPCMD_USAGE = "usage: dds step CARD STEP [--answers MESSAGE_ID] [--pr N] [--sha SHA40] [--repo OWNER/NAME] [--after-the-fact MERGE_SHA40] [--reason TEXT --dds N]   |   dds step --ping"
STEPCMD_REPLAY_MARGIN = 300  # seconds past the step's minutes before a run with no end is given up on (XLI-1208 fix 1)
STEPCMD_OK_OUTCOMES = ("inserted", "updated", "unchanged", "created", "ok")
# XLI-1358: a step's result is never lost. The run stops STEPCMD_POST_HEADROOM s before its code dies (exit 124); a save
# that gets no answer is tried again after each wait; a result still unsaved STEPCMD_ALERT_AFTER s after its end sends an ALERT.
STEPCMD_POST_HEADROOM = 120
STEPCMD_POST_RETRY_WAITS = (10, 30)
STEPCMD_ALERT_AFTER = 15 * 60
STEPCMD_KEPT_LINE = ("datastash: the step ran; its result is kept on disk and is sent again by every dds step and by this computer's "
                     "listener until dds has it (an ALERT goes out if dds still lacks it 15 minutes after the step ended).")
_STEPCMD_CHILD = []  # the running step command (Popen) and its timer, for the kill in cmd_step's finally


def _stepcmd_epoch(t):
    """Seconds since 1970 of an ISO UTC time (optional fractional seconds, Z), else None."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", t) if isinstance(t, str) else None
    try:
        return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")) + float(m.group(2) or 0) if m else None
    except (ValueError, OverflowError):
        return None


def _stepcmd_minutes(item):
    m = item.get("minutes") if isinstance(item, dict) else None
    return m if isinstance(m, (int, float)) and not isinstance(m, bool) and m > 0 else None


def _stepcmd_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def stepcmd_reachable(timeout=STEPCMD_PING_TIMEOUT):
    """One read-only, keyless GET of the features path: any answer below 5xx with a JSON body (or an error status below 5xx) is
    reachable; a connect error, a timeout, a 5xx or a non-JSON 200 is not. Spends nothing, posts nothing, writes nothing."""
    try:
        _status, _ctype, text = http("GET", FEATURES_PATH, key=None, timeout=timeout)
        json.loads(text)
        return True
    except ApiError as e:
        return e.status < 500
    except (ValueError, OSError, httpclient.HTTPException):
        return False


def _stepcmd_cache_path(workbook):
    return os.path.join(STATE, f"step-list-{workbook}.json")


def _stepcmd_cache(workbook):
    got = read_json(_stepcmd_cache_path(workbook), None) if os.path.exists(_stepcmd_cache_path(workbook)) else None
    return got if isinstance(got, dict) else {}


def stepcmd_list(workbook, repo):
    """The cached step list of this repo in this workbook (a list of {step, kind, argv, pass_word, minutes}), or None."""
    got = _stepcmd_cache(workbook).get(repo)
    return got if isinstance(got, list) else None


def _stepcmd_cache_put(workbook, repo, lst):
    if not (isinstance(repo, str) and repo and isinstance(lst, list)):
        return
    cache = _stepcmd_cache(workbook)
    cache[repo] = lst
    write_private(_stepcmd_cache_path(workbook), json.dumps(cache))


def _stepcmd_parse(args):
    """(card, step, flags) or (None, None, error text). --ping alone is ("--ping", None, {})."""
    if args in (["--ping"], ["--replay"]):
        return args[0], None, {}
    pos, flags, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a == "--said":
            if i + 1 >= len(args) or not args[i + 1].strip():
                return None, None, "--said needs the command to run"
            flags["said"] = args[i + 1]
            i += 2
        elif a == "--answers":  # XLI-1491: the message this step starts the work for; the step sends "started CARD STEP" to its asker
            if i + 1 >= len(args) or not re.fullmatch(r"[0-9]{1,16}", args[i + 1]):
                return None, None, "--answers needs the message id"
            flags["answers"] = args[i + 1]
            i += 2
        elif a == "--reason":  # XLI-1510: the lost-ready waiver's reason; the server judges its length
            if i + 1 >= len(args) or not args[i + 1].strip():
                return None, None, "--reason needs the reason text"
            flags["reason"] = args[i + 1]
            i += 2
        elif a == "--dds":  # XLI-1510: the dds message number behind the waiver
            if i + 1 >= len(args) or not re.fullmatch(r"[0-9]{1,16}", args[i + 1]):
                return None, None, "--dds is the message number"
            flags["dds"] = args[i + 1]
            i += 2
        elif a in ("--pr", "--sha", "--repo", "--after-the-fact"):
            if i + 1 >= len(args) or args[i + 1].startswith("--"):
                return None, None, f"{a} needs a value"
            v = args[i + 1]
            if a == "--pr" and not re.fullmatch(r"[0-9]{1,9}", v):
                return None, None, "--pr is the pull request number"
            if a == "--sha" and not re.fullmatch(r"[0-9a-f]{40}", v):
                return None, None, "--sha is the full 40-hex commit"
            if a == "--repo" and not re.fullmatch(r"[\w.-]+/[\w.-]+", v):
                return None, None, "--repo is OWNER/NAME"
            flags["after" if a == "--after-the-fact" else a[2:]] = v
            i += 2
        elif a.startswith("--"):
            return None, None, f"unknown option {a}"
        else:
            pos.append(a)
            i += 1
    if len(pos) != 2:
        return None, None, "needs a card and a step"
    return pos[0], pos[1], flags


def _stepcmd_scrub(text, code=None):
    """text with the single-use code (any run of 8+ of its characters) and any run of 8+ hex chars hidden (XLI-1207 H1)."""
    text = str(text)
    if isinstance(code, str):
        for i in range(max(len(code) - 7, 0)):
            frag = code[i:i + 8]
            if frag in text:
                text = text.replace(frag, "[hidden]")
    return re.sub(r"[0-9a-fA-F]{8,}", "[hidden]", text)


def _stepcmd_say_refusal(got):
    """Print why dds answered no (once). Never a cleared answer, and never any code text."""
    reason = ""
    if isinstance(got, dict):
        code = got.get("code") or got.get("error")
        if code == "feature_off" or got.get("reason") == "feature_off":
            print("datastash: steps are off here.")
            return
        reason = got.get("reason") or got.get("message") or code or ""
        reason = _stepcmd_scrub(reason, got.get("code"))
    print(f"datastash: step refused: {str(reason)[:300] or 'dds answered no'}")


def _stepcmd_self():
    return {"pid": os.getpid(), "pid_started": _proc_start(os.getpid())}


def _stepcmd_may_be_running(rec, workbook):
    """True while a record with no end may still be going. A dead pid, or a live one whose start time differs from the recorded one
    (pid reuse), is not running. When the helper _proc_start (comp_a_2) cannot tell, the run counts as maybe running (fail closed);
    either way it is given up on once it is older than the step's minutes (from the cached list) plus STEPCMD_REPLAY_MARGIN.
    No list entry: the pid check alone decides."""
    if rec.get("ended") or type(rec.get("pid")) is not int or not _alive(rec["pid"]):
        return False
    have, want = _proc_start(rec["pid"]), rec.get("pid_started")
    if have is not None and isinstance(want, str) and have != want:
        return False
    lst = stepcmd_list(workbook, rec.get("repo")) if isinstance(rec.get("repo"), str) and not rec.get("said") else None
    item = next((i for i in lst or [] if isinstance(i, dict) and i.get("step") == rec.get("step")), None)
    mins = item.get("minutes") if isinstance(item, dict) else None
    if isinstance(mins, bool) or not isinstance(mins, (int, float)):
        return True
    try:
        began = calendar.timegm(time.strptime(rec["started"], "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError, KeyError):
        return True
    return time.time() - began <= 2 * mins * 60 + STEPCMD_REPLAY_MARGIN  # XLI-1358: the code's life (2 x minutes) plus margin


STEP_MARKER = "step-marker-"
STEP_MARKER_STEPS = ("merge", "deploy")


def step_running():
    """XLI-1348: the step name of a live marker (a merge or deploy `dds step` running on this computer), else None. A marker
    whose pid is gone (or reused: the start time differs) is ignored."""
    try:
        names = sorted(n for n in os.listdir(STATE) if n.startswith(STEP_MARKER) and n.endswith(".json"))
    except OSError:
        return None
    for n in names:
        rec = read_json(os.path.join(STATE, n), {})
        if not isinstance(rec, dict) or type(rec.get("pid")) is not int or not _alive(rec["pid"]):
            continue
        have, want = _proc_start(rec["pid"]), rec.get("pid_started")
        if have is None or not isinstance(want, str) or have == want:
            return str(rec.get("step"))[:40]
    return None


def step_running_line():
    """One plain line naming the running step, or "" when none runs."""
    step = step_running()
    return f"datastash: a dds {step} step is running here; the update waits until it ends." if step else ""


def _stepcmd_write(path, rec):
    write_private(path, json.dumps(rec))


STEPCMD_LINE_CAP = 4096  # a longer output line can never meet a pass line
STEPCMD_SLOT_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def _stepcmd_rule(item, card):
    """(word, pass lines filled with the card or None, the refusal text or None) of a list item. The item's `pass` counts only
    as {"lines": [non-empty list of str]}; a line naming any slot but {card} cannot be filled, so the step is refused."""
    word = item.get("pass_word") if isinstance(item, dict) and isinstance(item.get("pass_word"), str) else None
    got = item.get("pass") if isinstance(item, dict) else None
    lines = got.get("lines") if isinstance(got, dict) else None
    if not (isinstance(lines, list) and lines and all(isinstance(t, str) for t in lines)):
        return word, None, None
    filled = [t.replace("{card}", str(card).upper()) for t in lines]
    if any(STEPCMD_SLOT_RE.search(t) for t in filled):
        return word, None, "datastash: the step list names a pass line this plugin cannot fill. Nothing run."
    return word, filled, None


def _stepcmd_unfilled(argv):
    """The first slot still written in a command's words ({any40} is matched by the hook, never filled), else None."""
    for a in argv:
        m = STEPCMD_SLOT_RE.search(a)
        if m:
            return m.group(0)
    return None


STEPCMD_CARDS_RE = re.compile(rb"datastash-cards: ([A-Z]+-[0-9]+(?: [A-Z]+-[0-9]+)*)\r?")
_STEPCMD_RUN_CARDS = {"part": b"", "lists": set(), "planned": None, "lines": {}}
STEPCMD_PLANNED_RE = re.compile(rb"datastash-planned-lines: ([0-9]{1,9})\r?")  # XLI-1433 Part C: pt-kit plan-check
STEPCMD_LINES_RE = re.compile(rb"datastash-lines: ([A-Z]+-[0-9]+) ([0-9]{1,9}|[0-9a-f]{12,40}) \+([0-9]{1,9}) -([0-9]{1,9})\r?")  # pr-lines (a plugin card: its merge sha)


def _stepcmd_cards(chunk):
    """XLI-1354: keep each whole output line `datastash-cards: XLI-a XLI-b` of the run (b"" ends it). XLI-1433 Part C:
    and the size lines: the last `datastash-planned-lines: N`, and each `datastash-lines: CARD PR +A -D` (per PR)."""
    st = _STEPCMD_RUN_CARDS
    *done, st["part"] = (st["part"] + chunk).split(b"\n")
    st["part"] = st["part"] if len(st["part"]) <= STEPCMD_LINE_CAP else b"x"
    for ln in done + ([] if chunk else [st["part"]]):
        m = STEPCMD_CARDS_RE.fullmatch(ln)
        if m:
            st["lists"].add(tuple(dict.fromkeys(m.group(1).decode().split())))
        m = STEPCMD_PLANNED_RE.fullmatch(ln)
        if m:
            st["planned"] = int(m.group(1))
        m = STEPCMD_LINES_RE.fullmatch(ln)
        if m:
            c, pr, a, d = m.group(1).decode(), m.group(2).decode(), int(m.group(3)), int(m.group(4))
            pr = int(pr) if pr.isdigit() else pr
            st["lines"][(c, pr)] = {"card": c, "pr": pr, "added": a, "deleted": d}


def _stepcmd_say_unfilled(slot):
    print(f"datastash: this step's command has a word that is matched, not filled ({slot}); run it as your steps file "
          "names it. Nothing run.")
    return 4


def _stepcmd_run(argv, top, env, word, lines=None, limit=None, minutes=None):
    """Run argv (no shell) in top, passing its output to the terminal, hashing it and scanning it in memory only: for word
    as a substring, and for a whole output line that EQUALS one of lines (one trailing \\r dropped, nothing else trimmed).
    (exit code, output sha256, saw word, met a line)."""
    argv = list(argv)
    if argv and argv[0].startswith("~/"):
        argv[0] = os.path.expanduser(argv[0])
    h, seen, tail, met, part, over = hashlib.sha256(), False, b"", False, b"", False
    want = {t.encode() for t in lines} if lines else set()
    wb = word.encode() if isinstance(word, str) and word else None
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    _STEPCMD_RUN_CARDS.update(part=b"", lists=set(), planned=None, lines={})
    try:
        proc = subprocess.Popen(argv, cwd=top, env=env, shell=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                start_new_session=True)
    except (OSError, ValueError) as e:
        msg = f"datastash: could not start the step command ({type(e).__name__})\n"
        sys.stdout.write(msg)
        sys.stdout.flush()
        return 127, hashlib.sha256(msg.encode()).hexdigest(), False, False
    fired = []

    def kill():  # XLI-1358: past the limit, the command's whole process group is stopped
        fired.append(True)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    timer = threading.Timer(limit, kill) if limit is not None else None
    _STEPCMD_CHILD[:] = [proc] + ([timer] if timer else [])
    if timer:
        timer.daemon = True
        timer.start()
    while True:
        chunk = proc.stdout.read1(65536)
        if not chunk:
            break
        h.update(chunk)
        _stepcmd_cards(chunk)
        if wb and not seen:
            buf = tail + chunk
            seen = wb in buf
            tail = buf[-(len(wb) - 1):] if len(wb) > 1 else b""
        if want and not met:
            for k, piece in enumerate(chunk.split(b"\n")):
                if k:  # a newline ended the line being read
                    met = met or (not over and (part[:-1] if part.endswith(b"\r") else part) in want)
                    part, over = b"", False
                if not over:
                    part += piece
                    if len(part) > STEPCMD_LINE_CAP:
                        part, over = b"", True
        sys.stdout.write(dec.decode(chunk))
        sys.stdout.flush()
    sys.stdout.write(dec.decode(b"", True))
    sys.stdout.flush()
    met = met or bool(want) and not over and (part[:-1] if part.endswith(b"\r") else part) in want
    rc = proc.wait()
    if timer:
        timer.cancel()
    _STEPCMD_CHILD[:] = []
    if fired and rc == -signal.SIGKILL:  # 124 only when the kill ended the child
        sys.stdout.write(f"datastash: the step ran out of time after {int(-(-limit // 60))} min"
                         + (f" (its Step list row allows {minutes:g} min)" if minutes else "") + "; it is recorded as a fail.\n")
        sys.stdout.flush()
        rc = 124
    return rc, h.hexdigest(), seen, met


def _stepcmd_post_ex(agent, key, row, code=None):
    """Post the fact. (kind, text): kind "ok", "dropped" (code_spent: already recorded), "down" (no answer or a 5xx) or "no"."""
    try:
        got = api_json("POST", ROWS_PATH, key, timeout=30,
                       body={"workbook_id": agent["workbook_id"], "tab": STEPCMD_TAB, "key": "key", "rows": [row]})
    except ApiError as e:
        body = e.body if isinstance(e.body, dict) else {}
        why = _stepcmd_scrub(body.get("message") or body.get("error") or body.get("code") or f"HTTP {e.status}", code)[:300]
        return ("down" if e.status >= 500 or body.get("error") == "not_json" else "no"), why
    except (OSError, httpclient.HTTPException):
        return "down", "dds could not be reached"
    res = got.get("row_results") if isinstance(got, dict) else None
    if isinstance(got, dict) and not res:
        refs = got.get("refusals")
        ref = next((r for r in refs if isinstance(r, dict) and r.get("index") == 0), None) if isinstance(refs, list) else None
        if ref:
            why = str(ref.get("reason") or "dds did not accept the fact")
            return ("dropped", "dropped") if why == "code_spent" else ("no", _stepcmd_scrub(why, code)[:300])
        if sum(n for n in (got.get(k) for k in ("inserted", "updated", "unchanged")) if isinstance(n, int)) >= 1:
            return "ok", "ok"
    res = res[0] if isinstance(res, list) and res and isinstance(res[0], dict) else {}
    reason = str(res.get("reason") or "")
    if reason == "code_spent":
        return "dropped", "dropped"
    if res.get("outcome") in STEPCMD_OK_OUTCOMES and not reason:
        return "ok", "ok"
    return "no", _stepcmd_scrub(reason or str(res.get("outcome") or "dds did not accept the fact"), code)[:300]


def _stepcmd_post(agent, key, row, code=None):
    """Post the fact. "ok", "dropped" (a replayed code: already recorded), or the text of why it was not recorded."""
    kind, text = _stepcmd_post_ex(agent, key, row, code)
    return text


def _stepcmd_finish(rec, path, argv, top, env, word, agent=None, key=None, row_keys=None, lines=None, limit=None, minutes=None):
    """Run, update the record, and (with agent) post. The exit code."""
    code_, out_sha, saw, met = _stepcmd_run(argv, top, env, word, lines, limit, minutes)
    pass_word = "none" if not (word or lines) else ("yes" if (not word or saw) and (not lines or met) else "no")
    rec.update({"exit_code": code_, "pass_word": pass_word, "output_sha256": out_sha, "ended": _stepcmd_now()})
    _stepcmd_cards(b"")
    named = _STEPCMD_RUN_CARDS["lists"] if rec.get("step") in STEP_MARKER_STEPS else set()
    rec.update({"run_cards": list(min(named))} if len(named) == 1 and len(min(named)) <= 20 else {})
    st = _STEPCMD_RUN_CARDS  # XLI-1433 Part C: the card's size, on its plan and merge facts only
    rec.update({"planned_lines": st["planned"]} if rec.get("step") == "plan" and st["planned"] is not None else {})
    rec.update({"lines": list(st["lines"].values())} if rec.get("step") == "merge" and st["lines"] else {})
    if len(named) > 1:
        print("datastash: the run named two different card lists; the fact is posted for the cleared card only.")
    _stepcmd_write(path, rec)
    if agent is None:
        print(STEPCMD_KEPT_LINE)
        return 5
    row = {k: rec[k] for k in row_keys}
    row.update({"run_cards": rec["run_cards"]} if rec.get("run_cards") else {})
    row.update({k: rec[k] for k in ("planned_lines", "lines") if k in rec})
    if _stepcmd_head_ok(rec):
        row["head"] = rec["head"]
    kind, why = _stepcmd_post_ex(agent, key, row, rec.get("code"))
    exp = _stepcmd_epoch(rec.get("expires"))
    for wait in STEPCMD_POST_RETRY_WAITS:  # XLI-1358: no answer: the same row and code again, while the code lives
        if kind != "down":
            break
        if exp is not None and time.time() < exp < time.time() + wait:
            continue
        time.sleep(wait)
        kind, why = _stepcmd_post_ex(agent, key, row, rec.get("code"))
    if kind in ("ok", "dropped"):
        _drop(path)
        return 2 if (code_ != 0 or pass_word == "no") else 0
    print(f"{STEPCMD_KEPT_LINE} dds answered: {why}")
    return 5


def _stepcmd_fill(argv, pr, sha_, card=None):
    out = []
    for a in argv:
        a = a.replace("{pr}", str(pr) if pr is not None else "{pr}")
        if card:
            a = a.replace("{card}", str(card).upper())
        if sha_:
            a = a.replace("{sha}", sha_).replace("{merge}", sha_).replace("{head}", sha_)
        out.append(a)
    return out


def _stepcmd_unreachable(agent, card, step, flags, top, env_base):
    wb = agent["workbook_id"]
    cache = _stepcmd_cache(wb)
    cache = {r: l for r, l in cache.items() if isinstance(l, list)}
    if not cache:
        print("datastash: no step list yet; run once with dds reachable.")
        return 3
    repo = flags.get("repo")
    if repo is None:
        if len(cache) > 1:
            print("datastash: dds is unreachable and the cached lists name several repos; run again with --repo " + " or ".join(sorted(cache)))
            return 3
        repo = next(iter(cache))
    elif repo not in cache:
        print(f"datastash: no cached step list for {repo}; run once with dds reachable.")
        return 3
    item = next((i for i in cache[repo] if isinstance(i, dict) and i.get("step") == step and i.get("kind") == "run"
                 and isinstance(i.get("argv"), list) and all(isinstance(a, str) for a in i["argv"])), None)
    if item is None:
        print(f"datastash: dds is unreachable and the cached list for {repo} has no runnable step {step}.")
        return 3
    text = "\0".join(item["argv"])
    missing = []
    if "{pr}" in text and "pr" not in flags:
        missing.append("--pr")
    if ("{sha}" in text or "{merge}" in text or "{head}" in text) and "sha" not in flags:
        missing.append("--sha")
    if missing:
        print("datastash: dds is unreachable and this step needs " + " and ".join(missing) + "; run again with it.")
        return 3
    pr = int(flags["pr"]) if "pr" in flags else None
    argv = _stepcmd_fill(item["argv"], pr, flags.get("sha"), card)
    word, lines, refusal = _stepcmd_rule(item, card)
    if refusal:
        print(refusal)
        return 1
    if _stepcmd_unfilled(argv):
        return _stepcmd_say_unfilled(_stepcmd_unfilled(argv))
    rec = {"cards": [card], "step": step, "repo": repo, "pr": pr, "sha": flags.get("sha"), "argv": argv, "unreachable": True,
           "started": _stepcmd_now(), "ended": None, **_stepcmd_self()}
    if _stepcmd_head(top):
        rec["head"] = _stepcmd_head(top)
    rec["record_id"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
    path = os.path.join(STATE, f"{STEPCMD_RECORD}{rec['record_id'][:16]}.json")
    _stepcmd_write(path, rec)
    return _stepcmd_finish(rec, path, argv, top, dict(env_base), word, lines=lines,
                           limit=2 * _stepcmd_minutes(item) * 60 if _stepcmd_minutes(item) else None, minutes=_stepcmd_minutes(item))


def _stepcmd_kept():
    """The kept records as (started, file name, path, record or None), oldest first by started (then by name)."""
    out = []
    try:
        names = sorted(n for n in os.listdir(STATE) if n.startswith(STEPCMD_RECORD) and n.endswith(".json"))
    except OSError:
        return out
    for n in names:
        path = os.path.join(STATE, n)
        rec = read_json(path, None)
        ok = isinstance(rec, dict) and isinstance(rec.get("cards"), list) and isinstance(rec.get("step"), str)
        started = rec.get("started") if ok and isinstance(rec.get("started"), str) else ""
        out.append((started, n, path, rec if ok else None))
    out.sort(key=lambda t: (t[0], t[1]))
    return out


def _stepcmd_record_id(rec):
    rid = rec.get("record_id")
    if isinstance(rid, str) and re.fullmatch(r"[0-9a-f]{64}", rid):
        return rid
    base = {k: v for k, v in rec.items() if k not in ("code", "expires", "record_id", "alerted")}
    return hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest()


def _stepcmd_unexpired(exp):
    """True when exp is an ISO UTC time (seconds, optional fractional seconds, Z; JS toISOString writes .000Z) still ahead of now."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", exp) if isinstance(exp, str) else None
    if m is None:
        return False
    try:
        return calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")) + float(m.group(2) or 0) > time.time()
    except (ValueError, OverflowError):
        return False


def _stepcmd_folder_repo(top):
    """XLI-1328: OWNER/NAME from the folder's remote (origin, else the only remote), or None."""
    names = _git(top, "remote").split()
    name = "origin" if "origin" in names else (names[0] if len(names) == 1 else None)
    if name is None:
        return None
    url = _git(top, "remote", "get-url", name).strip()
    m = re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9+.\-]*://(?:[^/@]+@)?[^/]+/|[^/@:\s]+@[^/:\s]+:)([\w.\-]+/[\w.\-]+?)(?:\.git)?/?", url)
    return m.group(1) if m else None


def _stepcmd_head(top):
    """XLI-1328: the folder's git HEAD as 40 lower-case hex, or None (no commit yet)."""
    h = _git(top, "rev-parse", "HEAD").strip().lower()
    return h if re.fullmatch(r"[0-9a-f]{40}", h) else None


def _stepcmd_head_ok(rec):
    h = rec.get("head")
    return h if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{40}", h) else None


def _stepcmd_replay_row(rec):
    """(row, code or None) of the post contract: coded when its code is unspent and unexpired, else an unreachable row."""
    code, exp = rec.get("code"), rec.get("expires")
    coded = isinstance(code, str) and re.fullmatch(r"[0-9a-f]{32}", code) is not None and _stepcmd_unexpired(exp)
    ended = rec.get("ended") if isinstance(rec.get("ended"), str) else None
    if rec.get("said") is True:
        csha, osha = rec.get("command_sha256"), rec.get("output_sha256")
        return {"said": True, "cards": rec.get("cards"), "step": rec.get("step"), "repo": rec.get("repo"), "pr": None, "sha": None,
                "command_sha256": csha if isinstance(csha, str) else None,
                "exit_code": rec.get("exit_code") if ended and type(rec.get("exit_code")) is int else None,
                "output_sha256": osha if ended and isinstance(osha, str) else None,
                "started": rec.get("started"), "ended": ended}, None
    if rec.get("helper") is True:  # XLI-1210: a review, plan-review or build fact (no argv, no run fields)
        row = {"cards": rec.get("cards"), "step": rec.get("step"), "repo": rec.get("repo"), "pr": rec.get("pr"),
               "sha": rec.get("sha"), "run_id": rec.get("run_id"), "verdict": rec.get("verdict"),
               "verdict_sha": rec.get("verdict_sha"), "plan_sha256": rec.get("plan_sha256"),
               "started": rec.get("started"), "ended": ended}
        if coded:
            row["code"] = code
            return row, code
        return None, None
    row = {"cards": rec.get("cards"), "step": rec.get("step"), "repo": rec.get("repo"), "pr": rec.get("pr"),
           "sha": rec.get("sha"), "argv": rec.get("argv"),
           "exit_code": rec.get("exit_code") if ended and type(rec.get("exit_code")) is int else None,
           "pass_word": rec.get("pass_word") if rec.get("pass_word") in ("yes", "no", "none") else "none",
           "output_sha256": rec.get("output_sha256") if ended else None, "started": rec.get("started"), "ended": ended}
    if _stepcmd_head_ok(rec):
        row["head"] = rec["head"]
    if coded:
        if isinstance(rec.get("run_cards"), list) and all(re.fullmatch(r"[A-Z]+-[0-9]+", str(c)) for c in rec["run_cards"]):
            row["run_cards"] = rec["run_cards"]
        row.update({k: rec[k] for k in ("planned_lines", "lines") if k in rec})  # XLI-1433 Part C: kept on a resend
        row["code"] = code
        return row, code
    row["unreachable"] = True
    row["record_id"] = _stepcmd_record_id(rec)
    return row, (code if isinstance(code, str) else None)


def _stepcmd_replay(agent, key, say_all, say=print):
    """Post the kept records, oldest first. A refusal or a failed post keeps that record and goes on to the next; a dds that does
    not answer stops it. 0 nothing is left, 5 some are kept, 3 dds is unreachable. Never runs or clears anything."""
    _helper_pending_retry(agent, key, say)  # XLI-1210: a helper fact whose clear did not answer at its stop
    kept = _stepcmd_kept()
    if not kept:
        if say_all:
            say("datastash: no kept step records.")
        return 0
    posted = left = 0
    for i, (_started, _name, path, rec) in enumerate(kept):
        if rec is None:
            left += 1
            say("datastash: a kept step record is unreadable; it is kept.")
            continue
        if _stepcmd_may_be_running(rec, agent["workbook_id"]):
            left += 1
            say(f"datastash: kept {','.join(c for c in rec['cards'] if isinstance(c, str))} {rec['step']}: still running")
            continue
        row, code = _stepcmd_replay_row(rec)
        if row is None:  # a helper fact whose code ran out: it reads "not recorded"
            _drop(path)
            say(f"datastash: dropped {','.join(c for c in rec['cards'] if isinstance(c, str))} {rec['step']}: its code expired, not recorded")
            continue
        kind, text = _stepcmd_post_ex(agent, key, row, code)
        if kind in ("ok", "dropped"):
            _drop(path)
            posted += 1
            continue
        if kind == "down" and not stepcmd_reachable(STEPCMD_PING_TIMEOUT):
            left += len(kept) - i
            if say_all:
                say(f"datastash: dds is not reachable; {left} kept step record(s) wait.")
            return 3
        left += 1
        cards = ",".join(c for c in rec["cards"] if isinstance(c, str))
        say(f"datastash: kept {cards} {rec['step']}: dds has not taken it yet ({text}); it is sent again later.")
        when = rec.get("ended") if isinstance(rec.get("ended"), str) else rec.get("started")
        t = _stepcmd_epoch(when)
        if t is None or time.time() - t < STEPCMD_ALERT_AFTER or rec.get("alerted"):
            continue
        try:  # XLI-1358: one ALERT to the agent's own inbox per record still unsaved 15 minutes after its step ended
            api_json("POST", INBOX_PATH, key, timeout=30, body={
                "workbook_id": agent["workbook_id"], "to": agent["name"], "kind": "alert",
                "subject": f"ALERT: {cards} {rec['step']} result not saved by dds",
                "message": f"The result of {cards} {rec['step']} (ended {when}) is kept on this computer and dds has not taken it "
                           f"({text}). It is sent again by every dds step and by the listener.",
                "idempotency_key": "stepcmd|" + _stepcmd_record_id(rec)})
            if os.path.exists(path):
                _stepcmd_write(path, {**rec, "alerted": _stepcmd_now()})
        except Exception:  # noqa: BLE001  not sent: tried again at the next replay
            pass
    if say_all:
        say(f"datastash: replay posted {posted}, {left} still kept.")
    return 5 if left else 0


def _stepcmd_said(agent, key, card, step, said, top):
    """Run the said command (no clear call, no code) and post a said row. 0 passed, 2 it failed, 5 not recorded (record kept), 4 usage."""
    try:
        argv = shlex.split(said)
    except ValueError:
        argv = []
    if not argv:
        print(f"datastash: --said needs a command to run.\n{STEPCMD_USAGE}")
        return 4
    repos = sorted(r for r, l in _stepcmd_cache(agent["workbook_id"]).items() if isinstance(r, str) and r and isinstance(l, list))
    rec = {"said": True, "cards": [card], "step": step, "repo": repos[0] if len(repos) == 1 else None, "pr": None, "sha": None,
           "command_sha256": hashlib.sha256(said.encode()).hexdigest(), "started": _stepcmd_now(), "ended": None, **_stepcmd_self()}
    rec["record_id"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
    path = os.path.join(STATE, f"{STEPCMD_RECORD}{rec['record_id'][:16]}.json")
    _stepcmd_write(path, rec)
    env = {k: v for k, v in os.environ.items() if k != STEPCMD_CODE_ENV}
    code_, out_sha, _saw, _met = _stepcmd_run(argv, top, env, None)
    rec.update({"exit_code": code_, "output_sha256": out_sha, "ended": _stepcmd_now()})
    _stepcmd_write(path, rec)
    print("datastash: said: this run never counts as a step.")
    row, _c = _stepcmd_replay_row(rec)
    kind, text = _stepcmd_post_ex(agent, key, row)
    if kind in ("ok", "dropped"):
        _drop(path)
        return 2 if code_ != 0 else 0
    print(f"datastash: the command ran, but its fact was not recorded ({text}); the record is kept.")
    return 5


def _stepcmd_lead(agent, here):
    """XLI-1488: a folder agent with no Step list rows of its own sends the step as the lead (DATASTASH_AGENT's one folder, else
    the nearest start folder above, up to HOME): (agent, key), None (keep this agent), or "no" (the name matches not exactly one)."""
    try:
        wb, key, tabs = agent["workbook_id"], dds_key(agent), []
        for t in api_json("GET", "/api/v1/agent/tabs?" + urllib.parse.urlencode({"workbook_id": wb}), key, timeout=10).get("tabs") or []:
            if t["name"] == "Step list" or t["name"].startswith("Step list - "):
                if any(isinstance(r, dict) and not r.get("deleted") and not r.get("written_by")
                       for r in all_tab_rows(key, wb, t["name"], 10) or []):
                    return None
        recs = (read_json(os.path.join(STATE, n), None) for n in os.listdir(STATE) if n.startswith(SESSION_STARTS))
        starts = {folder_key(r["folder"]) for r in recs if isinstance(r, dict) and isinstance(r.get("folder"), str) and os.path.isdir(r["folder"])}
        starts = {f for f in starts if f and folder_agent_here(f)}
        me, want, lead = agent["computer"], os.environ.get("DATASTASH_AGENT"), None
        if want:
            hit = [f for f in starts if agent_label(computer_agent(f)) == disp(want)]
            if len(hit) != 1:
                return "no"
            lead = hit[0]
        else:
            up = os.path.dirname(me)
            while not lead and (up + os.sep).startswith(HOME + os.sep):  # strictly above the session's folder, up to HOME
                lead = up if up in starts else None
                up = "" if up == HOME else os.path.dirname(up)
        if not lead or lead == me:
            return None
        call = FolderCall(lead)
        wb = computer_workbook(call, timeout=10)
        return (dict(computer_agent(lead), workbook_id=wb, sid=None), call) if wb else None
    except Exception:  # noqa: BLE001  any failed read keeps the folder agent: the step runs as it did
        return None


def _stepcmd_hand_close_row(agent, key, wb, card, repo, clear_body):
    """XLI-1493: a hand-close refused as not in the list gets the agent's own Step list row once (only when it already has an own row
    for this repo, so a helper's list is never started by it), then one more clear; None on any failure (the refusal stands)."""
    try:
        if not any(isinstance(r, dict) and not r.get("deleted") and not r.get("written_by") and (r.get("cells") or {}).get("repo") == repo
                   for r in all_tab_rows(key, wb, "Step list", 10) or []):
            return None
        me = agent.get("name")
        api_json("POST", ROWS_PATH, key, timeout=15, body={"workbook_id": wb, "tab": "Step list", "key": "id", "rows": [
            {"id": f"{me}/{repo}/hand-close", "agent": me, "repo": repo, "step": "hand-close", "command": f"echo hand close {card}", "minutes": 5}]})
        again = api_json("POST", STEPCMD_CLEAR_PATH, key, timeout=20, body=clear_body)
        return again if isinstance(again, dict) else None
    except Exception:  # noqa: BLE001
        return None


def cmd_step(args, pt=None):
    """`dds step CARD STEP [--pr N] [--sha SHA] [--repo R]` / `dds step --ping` (XLI-1207). XLI-1290: pt = {"agent", "here", "sha"}
    is the listener's own run of a PT start (parts/comp_t_30.py): the agent is given, and the step runs only when clear names that
    sha and the step is a run step. Without pt nothing here differs."""
    if list(args) in (["--help"], ["-h"]) and pt is None:  # XLI-1488 3b: the usage comes from this release's own text, no network
        print(STEPCMD_USAGE)
        return 0
    card, step, flags = _stepcmd_parse(list(args))
    if card is None:
        print(f"datastash: {flags}\n{STEPCMD_USAGE}")
        return 4
    if card == "--ping":
        ok = stepcmd_reachable(STEPCMD_PING_TIMEOUT)
        print("datastash: dds is reachable." if ok else "datastash: dds is not reachable.")
        return 0 if ok else 3
    try:
        ensure_dirs()
        if pt is not None:
            agent, here = pt["agent"], pt["here"]
        else:
            df = os.environ.get("DATASTASH_FOLDER")  # XLI-1488: a detached call's folder, as identity() reads it
            agent, here = _agent_here(["--folder", df] if df and not _claude_chain() and os.path.isabs(df) and os.path.isdir(df) else [])
            if agent is None:
                agent = dds_folder_agent(here)
    except GoneError:
        print("datastash: datastash was removed from this computer; nothing run.")
        return 1
    except ApiError as e:
        if e.status >= 500 or e.status == 0:
            print("datastash: dds is unreachable and this folder's agent is not known; nothing run.")
            return 3
        print("datastash: no agent here; nothing run.")
        return 1
    except (OSError, httpclient.HTTPException):
        print("datastash: dds is unreachable and this folder's agent is not known; nothing run.")
        return 3
    if agent is None or is_person(agent):
        print("datastash: no agent here; nothing run.")
        return 1
    key = dds_key(agent)
    lead = _stepcmd_lead(agent, here) if pt is None and key and card != "--replay" and isinstance(agent.get("computer"), str) else None
    if lead == "no":
        print(f'datastash: DATASTASH_AGENT "{os.environ.get("DATASTASH_AGENT")}" is no folder agent on this computer; nothing run.')
        return 1
    if lead:
        agent, key = lead
    if not key:
        print("datastash: no key for this agent; nothing run.")
        return 1
    if card == "--replay":
        return _stepcmd_replay(agent, key, True)
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = ""
    top = _git(cwd, "rev-parse", "--show-toplevel") if cwd else ""
    inside = False
    if top and os.path.isdir(top):
        sess = os.path.realpath(here)
        real = os.path.realpath(top)
        inside = real == sess or real.startswith(sess.rstrip(os.sep) + os.sep)
    if not inside:
        top = _git(here, "rev-parse", "--show-toplevel")
    if not top or not os.path.isdir(top):
        print("datastash: this folder is not in a git project; nothing run.")
        return 1
    if "said" in flags:
        _stepcmd_replay(agent, key, False)
        return _stepcmd_said(agent, key, card, step, flags["said"], top)
    land = step in ("land-start", "land-end") or step.startswith("land-alone-") or "after" in flags  # XLI-1488/XLI-1527: the land steps send pr and head in the clear call
    if "after" in flags and step not in ("merge", "ready-waive"):  # XLI-1499: a merge that already happened off PT; XLI-1510: the ready waiver
        print("datastash: --after-the-fact is for the merge step or ready-waive. Nothing run.")
        return 4
    if ("reason" in flags or "dds" in flags) and step != "ready-waive":
        print("datastash: --reason and --dds are for ready-waive. Nothing run.")
        return 4
    if "after" in flags and not stepcmd_reachable(STEPCMD_PING_TIMEOUT):
        print("datastash: --after-the-fact needs dds; nothing run.")
        return 3
    if {k: v for k, v in flags.items() if k not in ("answers", "after", "reason", "dds") and not (land and k in ("pr", "sha"))} and stepcmd_reachable(STEPCMD_PING_TIMEOUT):
        print("datastash: --pr, --sha and --repo are for when dds is unreachable; dds carries them in the clear. Nothing run.")
        return 4
    wb = agent["workbook_id"]
    _stepcmd_replay(agent, key, False)  # the kept records first; it never changes this step's exit
    clear_body = {"workbook_id": wb, "job": card, "step": step}
    if "after" in flags:
        clear_body["after"] = flags["after"]
    for k in ("reason", "dds"):
        if k in flags:
            clear_body[k] = flags[k]
    if land and "pr" in flags:
        clear_body["pr"] = int(flags["pr"])
    if land and "sha" in flags:
        clear_body["head"] = flags["sha"]
    folder_repo = _stepcmd_folder_repo(top)
    if folder_repo:
        clear_body["folder_repo"] = folder_repo
    try:
        got = api_json("POST", STEPCMD_CLEAR_PATH, key, timeout=20, body=clear_body)
    except GoneError:
        print("datastash: datastash was uninstalled from this computer; nothing run.")
        return 1
    except ApiError as e:
        if e.status >= 500 or e.body.get("error") == "not_json":
            got = None
        else:
            if isinstance(e.body.get("list"), list):
                _stepcmd_cache_put(wb, e.body.get("repo") or None, e.body["list"])
            body = dict(e.body)
            body.setdefault("code", body.get("error"))
            _stepcmd_say_refusal(body)
            return 1
    except (OSError, httpclient.HTTPException):
        got = None
    if (got is None or not isinstance(got, dict)) and pt is not None:
        # XLI-1290: a PT start runs only on a clear that names its sha; a failed clear never falls back to the offline list
        print("datastash: dds could not clear this step (dds unreachable); nothing run.")
        return 3
    if got is None or not isinstance(got, dict):
        return _stepcmd_unreachable(agent, card, step, flags, top, os.environ)
    if isinstance(got.get("list"), list):
        _stepcmd_cache_put(wb, got.get("repo"), got["list"])
    if got.get("cleared") is not True and step == "hand-close" and pt is None and "step not in your list" in str(got.get("reason")) \
            and isinstance(got.get("repo"), str):
        got = _stepcmd_hand_close_row(agent, key, wb, card, got["repo"], clear_body) or got  # XLI-1493: first use writes the agent's own row
    argv = got.get("argv")
    if got.get("cleared") is True:
        if not isinstance(got.get("code"), str) or not isinstance(argv, list) or not argv \
                or not all(isinstance(a, str) for a in argv):
            # a cleared answer carries a live code: never print it or hand the answer to the refusal printer
            sid = hashlib.sha256(got["code"].encode()).hexdigest()[:16] if isinstance(got.get("code"), str) else None
            print(f"datastash: step {step} cleared with no command to run (id {sid}); dds step runs only run steps. Nothing run."
                  if sid else f"datastash: step {step} cleared with no command to run; dds step runs only run steps. Nothing run.")
            return 1
    else:
        _stepcmd_say_refusal(got)
        return 1
    item = next((i for i in got.get("list") or [] if isinstance(i, dict) and i.get("step") == got.get("step")), None)
    if pt is not None and (got.get("sha") != pt["sha"] or not isinstance(item, dict) or item.get("kind") != "run"):
        print(f"datastash: step {step} is not the one the start named; nothing run.")
        return 1
    word, lines, refusal = _stepcmd_rule(item, card)
    if refusal:
        print(refusal)
        return 1
    if _stepcmd_unfilled(argv):
        return _stepcmd_say_unfilled(_stepcmd_unfilled(argv))
    code = got["code"]
    if flags.get("answers"):
        try:  # XLI-1491: the reply that closes the answer clock ("work started"); never in the step's way
            api_json("POST", INBOX_PATH, key, timeout=15, body={
                "workbook_id": wb, "reply_to": int(flags["answers"]), "kind": "chatter", "message": f"started {card} {step}",
                "idempotency_key": f"stepanswer|{flags['answers']}|{card}|{step}"})
        except Exception:  # noqa: BLE001
            pass
    rec = {"code": code, "cards": got.get("cards"), "step": got.get("step"), "repo": got.get("repo"), "pr": got.get("pr"),
           "sha": got.get("sha"), "argv": argv, "expires": got.get("expires"), "started": _stepcmd_now(), "ended": None,
           **_stepcmd_self()}
    head = _stepcmd_head(top)  # XLI-1328: read once, before the command runs
    if head:
        rec["head"] = head
    path = os.path.join(STATE, f"{STEPCMD_RECORD}{hashlib.sha256(code.encode()).hexdigest()[:16]}.json")
    _stepcmd_write(path, rec)
    env = dict(os.environ)
    env[STEPCMD_CODE_ENV] = code
    mark = os.path.join(STATE, f"{STEP_MARKER}{os.getpid()}.json") if got.get("step") in STEP_MARKER_STEPS else None
    if mark:  # XLI-1348: a restart or update waits while this merge or deploy runs
        _stepcmd_write(mark, {"pid": os.getpid(), "pid_started": rec.get("pid_started"), "step": got["step"]})
    # XLI-1358: the limit is the code's own life less the save's headroom (floor 5 s), else 2 x the row's minutes, else none
    mins, exp = _stepcmd_minutes(item), _stepcmd_epoch(rec.get("expires"))
    limit = max(exp - time.time() - STEPCMD_POST_HEADROOM, 5) if exp is not None else (2 * mins * 60 if mins else None)
    olds = {}
    if pt is None and threading.current_thread() is threading.main_thread():  # a SIGTERM or SIGHUP also runs the finally
        olds = {s: signal.signal(s, lambda n, _f: sys.exit(128 + n)) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        return _stepcmd_finish(rec, path, argv, top, env, word, agent, key,
                               ("code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word", "output_sha256",
                                "started", "ended"), lines, limit, mins)
    finally:
        for s, h in olds.items():
            signal.signal(s, h if h is not None else signal.SIG_DFL)
        for t in _STEPCMD_CHILD[1:]:
            t.cancel()
        if _STEPCMD_CHILD and _STEPCMD_CHILD[0].poll() is None:  # Ctrl-C or a kill: the step command does not run on
            try:
                os.killpg(_STEPCMD_CHILD[0].pid, signal.SIGKILL)
            except OSError:
                pass
        _STEPCMD_CHILD[:] = []
        if mark:
            _drop(mark)
