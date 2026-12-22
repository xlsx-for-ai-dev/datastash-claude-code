def _save_page(sid, n, wb, target, nxt):
    if not sid:
        return
    try:
        ensure_dirs()
        if nxt is None:
            write_private(_page_path(sid), "{}")
        else:
            write_private(_page_path(sid), json.dumps({"n": n, "workbook_id": wb, "target": target, "next": nxt,
                                                       "at": time.time(), "prompt_n": prompt_count(sid)}))
    except OSError:
        pass


def _detail_lines(row, target, n, now):
    """(head, items): everything stored for number n, one line per card, running item, waiting and done entry, so a
    screen can stop between any two of them. The agent's own words come first."""
    if target.get("person_ask"):  # XLI-388: datastash's own ask, or a default taken: all of it is in the list's line
        a = dict(target, kind=target["person_ask"], agent=_clean(target.get("agent"), 200), text=_clean(target.get("text"), 400),
                 options=[o for o in target.get("options") or [] if isinstance(o, str)])
        return [person_ask_line(n, a)], []
    if row is None:
        return [f'{n} was "{_clean(target["agent"], 64)}", which has no status now.'], []
    if target.get("ask"):
        a = next((x for x in row["asks"] if x["id"] == target["ask"]), None)
        if a is None:
            return [f"Ask {n} of \"{row['agent']}\" is answered or gone."], []
        return [f"{n}. Ask from {_b(row['agent'])}: {ask_line(a)}", f"   {context_line(row, now)}",
                a["details"] or "(no more detail stored for this ask)"], []
    head = [f"{n}. {_b(row['agent'])}" + (f" · {row['project']}" if row.get("project") else "") + f" — {_doing(row, now)}",
            f"   {context_line(row, now)}", row["details"] or "(no more detail stored)"]
    items = [card_line(c) for c in row["cards"]]
    items += ["running: " + x["what"] + (f" on {x['on']}" if x["on"] else "") + (" (STUCK)" if x["stuck"] else "")
              for x in row["running"]]
    items += [x for x in extra_lines(dict(row, cards=[], running=[], waiting_on=[], done_asked=[]))]  # health, one line
    items += ["waiting on: " + (f"{x['who']} for " if x["who"] else "") + x["what"] for x in row["waiting_on"]]
    items += ["you asked: " + x["request"] + (" ✓" + (f" ({x['proof']})" if x["proof"] else "") if x["done"]
                                              else " (not done yet)") for x in row["done_asked"]]
    return head, [f"   {x}" for x in items]


def render_status_details(here, me, n, live_timeout=10, for_person=False, more=False):
    """'full context of N': straight from the stored row, against the list this session showed. for_person: the local
    copy only, as plain text the plugin shows itself. Returns [] when this session showed no number N.
    XLI-339: one bounded screen (SHOW_CHARS; a display bound, nothing stored is cut); past it, how many more lines and
    "say 'more of N'". more ("more of N"): the next screen after this session's last one of N, else from the top."""
    sid = _sid_of(me)
    page = _read_page(sid, n) if more else None
    if page is not None:
        target, wb = page["target"], page.get("workbook_id")
    else:
        view = read_view(sid)
        target = (view or {}).get("numbers", {}).get(str(n))
        if target is None:
            return []
        wb = view.get("workbook_id")
    c, note = load_status(here, me, live_timeout=live_timeout, live=not for_person)
    if c is None or c.get("workbook_id") != wb:
        return []
    key = (str(target["agent"]).lower(), str(target.get("project") or "").lower())
    row = next((r for r in c.get("agents", []) if _row_key(r) == key), None)
    now = time.time()
    _PLAIN[0] = for_person
    try:
        head, items = _detail_lines(row, target, n, now)
    finally:
        _PLAIN[0] = False
    start = min(page["next"], len(items)) if page is not None else 0
    screen = _Screen(SHOW_CHARS - 300)  # room for the head line and the "more" line
    if start == 0:
        screen.add(head)
    else:
        screen.add([head[0] + " (continued)"])
    i = start
    while i < len(items) and (i == start or screen.fits([items[i]])):
        screen.add([items[i]])
        i += 1
    body = screen.lines
    if i < len(items):
        rest = len(items) - i
        body.append(f"{rest:,} more line{'s' if rest != 1 else ''} not shown: say 'more of {n}' to see the next ones.")
        _save_page(sid, n, wb, target, i)
    else:
        if start > 0:
            body.append(f"That is all of {n}.")
        _save_page(sid, n, wb, target, None)
    what = "more of" if start > 0 else "full context of"
    if for_person:
        return [f"{STATUS_HEAD}: {what} {n} {_freshness(c, now, note)}", STATUS_WORDS_LINE] + body
    return _framed_block(body) + [_freshness(c, now, note)]


# --- writing this agent's own status

# XLI-328 (P7): every git call the plugin makes goes through git_argv: only the subcommands it uses, and the settings
# that can run a command or a hook blanked (a repo's own config, the user's, the system's), so reading a repo runs
# nothing of the repo's choosing.
GIT_SUBCOMMANDS = ("rev-parse", "log", "remote", "ls-tree", "ls-files", "cat-file")
GIT_BLANKS = ("core.fsmonitor=", "core.hooksPath=/dev/null", "core.alternateRefsCommand=", "core.sshCommand=",
              "credential.helper=", "diff.external=", "core.pager=cat", "core.untrackedCache=false",
              "log.showSignature=false", "pager.log=false", "pager.show=false")
# log.showSignature runs gpg.program (or gpg.ssh.program / gpg.x509.program); pager.<cmd> overrides core.pager. A
# repo's .gitattributes can name a diff driver (diff.<x>.command / .textconv) that no -c can blank by name, so a log
# call also gets --no-ext-diff --no-textconv.
GIT_LOG_FLAGS = ("--no-ext-diff", "--no-textconv")


def git_argv(here, args):
    """(argv, env) for one plugin git call in folder here. Raises ValueError for a subcommand the plugin does not use."""
    args = list(args)
    if not args or args[0] not in GIT_SUBCOMMANDS:
        raise ValueError("git subcommand not allowed")
    argv = ["git", "-C", here]
    for b in GIT_BLANKS:
        argv += ["-c", b]
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_EXTERNAL_DIFF", "GIT_SSH", "GIT_SSH_COMMAND",
              "GIT_ASKPASS", "GIT_PAGER", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"):
        env.pop(k, None)
    if args[0] == "log":
        args[1:1] = list(GIT_LOG_FLAGS)
    return argv + args, env


def _git(here, *args):
    try:
        argv, env = git_argv(here, args)
        r = subprocess.run(argv, capture_output=True, text=True, timeout=2, env=env)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""


def git_context(here):
    """What git says about the folder (never guessed): project, branch, last commit subject."""
    top = _git(here, "rev-parse", "--show-toplevel")
    branch = _git(here, "rev-parse", "--abbrev-ref", "HEAD") if top else ""
    return {"project": os.path.basename(top or here.rstrip("/")) or "", "branch": "" if branch == "HEAD" else branch,
            "last_commit": _git(here, "log", "-1", "--format=%s") if top else ""}


CLAIM_KINDS = ("tests_pass", "pr_open", "merged", "ci_green", "done")
CLAIM_REF_KEYS = ("repo", "pr", "run_id", "sha")
_CLAIM_FULL_RE = re.compile(r"(?:github\.com/)?([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+?)(?:#|/pull/)(\d+)")
_CLAIM_NUM_RE = re.compile(r"^#?(\d+)$")


def _norm_claim(c):
    """One claim {kind, ref} for the status, or None: a bad kind, an empty or over-long ref is dropped (the server
    refuses a whole status on a bad kind, so one bad claim never costs it)."""
    if not isinstance(c, dict) or c.get("kind") not in CLAIM_KINDS:
        return None
    ref = c.get("ref")
    if isinstance(ref, str):
        ref = ref.strip()
        if not ref or len(ref) > 200:
            return None
    elif isinstance(ref, dict):
        ref = {k: (v if isinstance(v, int) and not isinstance(v, bool) else _clean(v, 200)) for k, v in ref.items()
               if k in CLAIM_REF_KEYS and (isinstance(v, str) and 0 < len(v.strip()) <= 200
                                           or isinstance(v, int) and not isinstance(v, bool))}
        if not ref:
            return None
    else:
        return None
    return {"kind": c["kind"], "ref": ref}


def _repo_slug(here):
    """owner/repo from the folder's origin (a GitHub host only), else ''."""
    url = _git(here, "remote", "get-url", "origin")
    m = FP_REMOTE_RE.search(url) if url else None
    if not m or "github" not in url.lower():
        return ""
    return m.group(1)


def _derive_claims(data, ctx, slug):
    """PR claims from the agent's own words: pr, its cards' steps, its done answers. Nothing without a slug."""
    out = []
    if not slug:
        return out
    pr = str(ctx.get("pr") or "")
    m = _CLAIM_NUM_RE.match(pr.strip())
    num = m.group(1) if m else ""
    ref = f"{slug}#{num}" if num else ""
    if not num:
        f = _CLAIM_FULL_RE.search(pr)
        ref, num = (f"{f.group(1)}#{f.group(2)}", f.group(2)) if f else ("", "")
    if ref:
        merged = False
        for c in _list(data.get("cards")):
            cc = _norm_card(c)
            if cc and (_CLAIM_NUM_RE.match(cc["id"]) or _CLAIM_FULL_RE.search(cc["id"])):
                n = (_CLAIM_NUM_RE.match(cc["id"]) or _CLAIM_FULL_RE.search(cc["id"]))
                if n.group(n.lastindex) == num and cc["step"] in ("merged", "live", "live_check"):
                    merged = True
        out.append({"kind": "merged" if merged else "pr_open", "ref": ref})
    for d in _list(data.get("done_asked")):
        d = _norm_done(d)
        if not d or not d["done"]:
            continue
        f = _CLAIM_FULL_RE.search(d["proof"])
        if f:
            out.append({"kind": "done", "ref": f"{f.group(1)}#{f.group(2)}"})
        elif ref and re.search(r"(?<![\w/])#" + num + r"\b", d["proof"]):
            out.append({"kind": "done", "ref": ref})
    return out


def build_status(data, here, agent_name, project):
    """The row this agent writes for one project: its words, plus what git says where it did not say it."""
    if not isinstance(data, dict):
        die('send a JSON object: {"doing": "...", "details": "...", "asks": [...], "tests": "..."}')
    doing = _clean(data.get("doing"), 600)
    if not doing:
        die('"doing" is needed: two or three plain sentences: what you are doing, why, and where it stands')
    g = git_context(here)
    given = data.get("context") if isinstance(data.get("context"), dict) else {}
    pick = lambda k: _clean(data.get(k) if data.get(k) not in (None, "") else given.get(k), 120)
    ctx = {"project": project, "branch": pick("branch") or g["branch"], "pr": pick("pr"),
           "tests": pick("tests"), "last_change": pick("last_change") or _clean(g["last_commit"], 80),
           "as_of": {"git": int(time.time())}}
    claims = []
    for c in [x for x in (_norm_claim(c) for c in _list(data.get("claims"))) if x] + _derive_claims(data, ctx, _repo_slug(here)):
        if not any(c["kind"] == k["kind"] and c["ref"] == k["ref"] for k in claims):
            claims.append(c)
    asks = [x for x in (_norm_ask(a) for a in _list(data.get("asks"))) if x]
    return {"agent": agent_name, "project": project, "doing": doing, "details": _clean(data.get("details"), 2000),
            "context": ctx, "asks": asks, "cards": [x for x in (_norm_card(c) for c in _list(data.get("cards"))) if x],
            "running": [x for x in (_norm_running(c) for c in _list(data.get("running"))) if x],
            "health": _norm_health(data.get("health")),
            "done_asked": [x for x in (_norm_done(c) for c in _list(data.get("done_asked"))) if x],
            "waiting_on": [x for x in (_norm_waiting(c) for c in _list(data.get("waiting_on"))) if x],
            "claims": claims, "version": None, "sequence": None, "updated_at": time.time()}


def status_body(row, workbook_id, setup=None):
    """POST /api/v1/agent/status: the caller's own row for one project. XLI-508: health.setup is the plugin's own setup
    state (codes and versions only), never the agent's words."""
    health = dict(row["health"])
    health.pop("setup", None)
    if setup:
        health["setup"] = setup
    return {"workbook_id": workbook_id, "project": row["project"], "doing": row["doing"], "details": row["details"],
            "context": row["context"],
            "asks": [{k: a[k] for k in ("id", "text", "touches", "if_yes", "if_no", "details")} for a in row["asks"]],
            "cards": row["cards"], "running": row["running"], "health": health,
            "done_asked": row["done_asked"], "waiting_on": row["waiting_on"],
            **({"claims": row["claims"]} if row.get("claims") else {})}


def _written_path(s):
    return os.path.join(STATE, f"status-written-{s}")


def _outbox_path(s):
    return os.path.join(STATE, f"status-out-{s}.json")


def _snap_path(s):
    return os.path.join(STATE, f"status-snap-{s}.json")


def spawn_detached(argv, cwd, env=None):
    """Start argv on its own (new session, no terminal); the caller goes on at once. env: the child's whole environment
    (None: this process's)."""
    subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True, env=env)


def save_own_status(agent, here, data):
    """Save one status for agent's project at `here`: the outbox, the local copy, the work snapshot; send it in the
    background only when the person said yes to this project. Returns (row, how it was sent)."""
    folder = linked_folder(agent, here)
    _CUT[0] = False
    try:
        whole = build_status(data, here, agent["name"], _project_name(folder))
    finally:
        _CUT[0] = True
    row = build_status(data, here, agent["name"], _project_name(folder))
    for a, w in zip(row["asks"], whole["asks"]):
        a["id"] = w["id"]  # one id for an ask, from its whole words
    s = agent["slug"]
    private = agent_private(agent)  # XLI-328 card 3: kept in the outbox only, never sent or put in the shared copy
    ok = consent_for(folder) and not private
    ensure_dirs()
    seq = secrets.token_hex(6)
    ctx_given = data.get("context") if isinstance(data.get("context"), dict) else {}
    last_given = bool(_clean(data.get("last_change") or ctx_given.get("last_change"), 80))
    via = {"computer": agent["computer"], "sid": agent.get("sid")} if isinstance(agent.get("computer"), str) else {}
    write_private(_outbox_path(s), json.dumps({"seq": seq, "here": here, **via,  # XLI-556: sent on the computer's sign-in
                                               "body": status_body(whole, agent["workbook_id"], setup=setup_for_status(s)),
                                               "pr_given": bool(row["context"]["pr"]), "cards_given": bool(row["cards"]),
                                               "last_given": last_given, "consent": ok, "written_at": row["updated_at"]}))
    if not private:
        put_own_row(agent["workbook_id"], row)
    write_private(_written_path(s), json.dumps({"at": time.time()}))
    try:
        write_private(_snap_path(s), json.dumps({"at": time.time()}))
    except OSError:
        pass
    if private:
        return row, PRIVATE_STATUS
    if not ok:
        return row, ("kept on this machine only: the person has not turned on keeping for this project (they turn it "
                     "on by typing the keep phrase)")
    try:
        spawn_detached([sys.executable, os.path.abspath(__file__), "status-send", s, seq], here)
        return row, "sending to datastash in the background"
    except OSError as e:
        log(s, f"status: background send not started ({type(e).__name__})")
        return row, "the background send could not start; the listener sends it later"
