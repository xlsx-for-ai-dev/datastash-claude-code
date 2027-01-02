# XLI-1165a (XLI-1132 section C, behind dogfood_on("process-steps")): before a Bash call runs a command that the folder's own
# .datastash-steps.json names as a step (a merge, a deploy, a card close), the step's row goes to "Card steps" (or
# DATASTASH_STEP_TAB); a row the workbook's hard rules refuse (rule_broken) stops the command with the rule's own reason.
# The match is local (no call, no subprocess) and reads command position only, so any other command goes on untouched.
# No command text leaves the computer. DDS_EXEMPT=<reason> before the command is the row's exempt cell, as given: the
# plugin does not judge it, the workbook's rules do. Anything it can't tell lets the command run, and says so to the AI
# once a session.
CMD_STEPS_FILE = ".datastash-steps.json"  # {"steps": [{"step": "merge", "run": "land-pr {pr}", "repo": "owner/name"}]}
CMD_WRAP = frozenset("sudo nohup setsid env command exec time nice timeout ssh bash sh do then else if while ! {".split())
CMD_WRAP_ARG = ("-u", "-o", "-i", "-p", "-l")  # a wrapper's option that takes the next word
CMD_HEREDOC_RE = re.compile(r"((?<!<)<<(?!<)-?[ \t]*(['\"]?)(\w+)\2[^\n]*\n).*?(?:^[ \t]*\3[ \t]*$|\Z)", re.S | re.M)
CMD_SLOTS = {"{pr}": re.compile(r"\d{1,9}"), "{head}": re.compile(r"[0-9a-f]{40}"),
             "{card}": re.compile(r"[A-Za-z]{2,10}-\d{1,7}"), "{any40}": re.compile(r"[0-9a-f]{40}")}
CMD_READ_LINE = ("datastash: this command is a recorded step ({step}). Run one step per command, with the PR number, the full "
                 "40-character sha or the card id written out in it (no variable). It was not run.")
CMD_SPLIT_LINE = ("datastash: this command is a recorded step ({step}) and its sha word is an unquoted command substitution, "
                  "which splits into several words. Put it in double quotes (\"$(...)\"). It was not run.")
CMD_CARD_LINE = ("datastash: no card was found for this {step}. Put DDS_CARD=<CARD> right before the command. It was not run.")
CMD_OPEN_NOTE = ("datastash: this {step} was not checked against the process rules (datastash, GitHub or the step tab did not "
                 "answer, or process steps are off here); it ran.")


def _cmd_steps(here):
    """The folder's step commands [(step, [pattern words], repo)], [] with no (or no readable) file."""
    got = read_json(os.path.join(here, CMD_STEPS_FILE), {}) if here else {}
    out = []
    for e in got.get("steps") or [] if isinstance(got, dict) and isinstance(got.get("steps"), list) else []:
        run = e.get("run") if isinstance(e, dict) else None
        if isinstance(run, str) and run.split() and re.fullmatch(r"[a-z][a-z-]{0,30}", str(e.get("step"))):
            out.append((e["step"], run.split(), e.get("repo") if re.fullmatch(r"[\w.-]+/[\w.-]+", str(e.get("repo"))) else None))
    return out


def _cmd_runs(cmd, depth=0):
    """(leading NAME=value words, the words from the command itself on) of each simple command in a shell line."""
    lex = shlex.shlex(CMD_HEREDOC_RE.sub(r"\1", cmd.replace("\\\n", " ")), posix=True, punctuation_chars=";&|()\n")
    lex.whitespace, lex.whitespace_split = " \t\r", True
    runs, cur = [], []
    for w in list(lex) + [";"]:
        if w and not w.strip(";&|()\n"):
            runs, cur = runs + [cur], []
        else:
            cur.append(w)
    for words in runs:
        sets, i, hosts = {}, 0, 0
        while i < len(words):
            w = words[i]
            m = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", w, re.S)
            if m:
                sets[m.group(1)] = m.group(2)
            elif os.path.basename(w) in CMD_WRAP:
                hosts = 1 if w == "ssh" else hosts
            elif w in CMD_WRAP_ARG:
                i += 1
            elif i and re.search(r"\s", w) and depth < 3:  # ssh HOST "..." or bash -c "..."
                yield from _cmd_runs(w, depth + 1)
                break
            elif not (w.startswith("-") or re.fullmatch(r"\d+[smh]?", w)):
                if not hosts:
                    yield sets, words[i:]
                    break
                hosts = 0
            i += 1


def cmd_step_hits(cmd, steps):
    """[(step, repo, {slot: value or None}, sets)] of the step commands this line runs; None: a value it can't read."""
    hits = []
    for sets, words in _cmd_runs(cmd):
        for step, pat, repo in steps:
            got = {}
            if os.path.basename(words[0]) != pat[0] or len(words) < len(pat):
                continue
            for p, w in zip(pat[1:], words[1:]):
                if p not in CMD_SLOTS:
                    if p.lower() != w.lower():
                        break
                elif CMD_SLOTS[p].fullmatch(w):
                    got[p] = w
                elif p == "{any40}" and ("$" in w or "`" in w):  # a variable: its value is never used, so nothing is recorded
                    pass
                elif "$" in w or "`" in w or (p == "{head}" and re.fullmatch(r"[0-9a-f]{7,39}", w)):
                    got[p] = None
                else:
                    break
            else:
                hits.append((step, repo, got, sets))
                break
    return hits


def cmd_split_step(cmd, steps):
    """The step whose {any40} word is an unquoted command substitution (it splits into words, so nothing matches and the
    step would run unrecorded), else None."""
    for _sets, words in _cmd_runs(cmd):
        for step, pat, _repo in steps:
            if os.path.basename(words[0]) != pat[0]:
                continue
            for p, w in zip(pat[1:], words[1:]):
                if p == "{any40}":
                    if w.endswith("$") or w.count("`") % 2:
                        return step
                    break
                if p in CMD_SLOTS and not CMD_SLOTS[p].fullmatch(w) or p not in CMD_SLOTS and p.lower() != w.lower():
                    break
    return None


def _cmd_deny(line):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": line}}


def step_gate(inp):
    """PreToolUse of a Bash call: the deny for a step the hard rules refuse, a note (a str) once a session when it could
    not check, else None."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse" or inp.get("tool_name") != "Bash":
        return None
    cmd, tid = (inp.get("tool_input") or {}).get("command"), inp.get("tool_use_id")
    steps = _cmd_steps(project_of(inp)) if isinstance(cmd, str) and isinstance(tid, str) and tid else []
    if not any(pat[0] in cmd for _s, pat, _r in steps):
        return None
    hits = cmd_step_hits(cmd, steps)
    if not hits:
        bad = cmd_split_step(cmd, steps)
        return _cmd_deny(CMD_SPLIT_LINE.format(step=bad)) if bad and _helper_kept(inp) and dogfood_on(HELPER_FEATURE) else None
    if not _helper_kept(inp):
        return None
    t0, (step, repo, got, sets) = time.time(), hits[0]
    try:
        agent, key = _helper_agent(inp) if dogfood_on(HELPER_FEATURE) else (None, None)
        if agent is None:
            raise OSError("off, or no answer")
        if len(hits) > 1 or None in got.values():
            return _cmd_deny(CMD_READ_LINE.format(step=step))
        head, card = got.get("{head}") or "", held_card(sets.get("DDS_CARD") or got.get("{card}"))
        if repo and (got.get("{pr}") or (head and card is None)):
            if time.time() - t0 > 7:
                raise OSError("too slow to ask GitHub inside the hook's time")
            pr = _trk_gh([f"repos/{repo}/pulls/{got['{pr}']}" if got.get("{pr}") else f"repos/{repo}/commits/{head}/pulls"], timeout=4)
            pr = (pr[0] if pr else {}) if isinstance(pr, list) else pr
            ref = pr.get("head") or {}
            head = ref.get("sha") if got.get("{pr}") else head
            card = card or held_card(pr.get("title")) or held_card(ref.get("ref"))
        if card is None:
            return _cmd_deny(CMD_CARD_LINE.format(step=step))
        last = os.path.join(STATE, "step-head-" + card)  # the sha this card's last deploy step named (for its close)
        if not got.get("{pr}") and not head:
            head = sets.get("DDS_HEAD") or read_json(last, {}).get("head") or ""
        row = {"step_id": f"{card}/{step}/{tid}", "card": card, "step": step, "head": head,
               "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "note": f"command {tid}"}
        if got.get("{pr}"):
            row["pr"] = got["{pr}"]
        if repo:
            row["repo"] = repo  # XLI-1172a: every command row says its repo (the rules scope on it)
        if sets.get("DDS_EXEMPT"):
            row["exempt"] = sets["DDS_EXEMPT"]  # as given: the workbook's rules judge it, never the plugin
        flagged = []
        res = _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id", row, flagged)
    except Exception:  # noqa: BLE001  can't tell: the command runs
        mark = os.path.join(STATE, f"step-open-told-{this_session(inp)['sid'] or 'none'}")
        if os.path.exists(mark):
            return None
        ensure_dirs()
        write_private(mark, "1")
        return CMD_OPEN_NOTE.format(step=step)
    reason = res.get("reason") if res.get("outcome") == "refused" else None
    if isinstance(reason, str) and reason.startswith("rule_broken"):
        return _cmd_deny("datastash: " + _clean(reason, 500))
    note = None
    if res.get("outcome") != "refused" and flagged:  # XLI-1168: a hardened rule's flag on this save stops the command
        stop, note, rid = rules_judge(inp, agent, key, tid, card, row["step_id"], flagged, "The command was not run.")
        if stop:
            try:
                _helper_post(agent, key, _step_tab(), "step_id", {"step_id": row["step_id"], "ended": _step_now(), "result": "blocked " + rid})
            except Exception:  # noqa: BLE001  the block stands
                pass
            return _cmd_deny(stop)
    if res.get("outcome") != "refused":  # XLI-1172a: kept so the command's own end is written (by tool_use_id)
        try:
            ensure_dirs()
            write_private(_step_run_path(tid), json.dumps({"step_id": row["step_id"], "step": step, "repo": repo,
                                                           "pr": got.get("{pr}"), "head": head}))
        except OSError:
            pass
    if got.get("{head}"):
        write_private(last, json.dumps({"head": head}))
    return note


# --- XLI-1172a: the end of a recorded command, the merge's diff facts, the review's diff hash, and "gone" for helpers
# whose session ended. Only hashes, shas, branch names and exit codes leave the computer (never a prompt or code text).
# The GitHub work runs in a detached background run ("step-facts") so no hook goes over its time.
STEP_RUN = "step-run-"
STEP_EXIT_RE = re.compile(r"exit code:?\s*(-?\d+)", re.I)
STEP_BIG = ("tool_response", "tool_input", "error", "last_assistant_message", "prompt")
STEP_LINE_RE = re.compile(r"^(?:diff --git |\+(?!\+\+)|-(?!--))")


def _step_run_path(tid):
    return os.path.join(STATE, STEP_RUN + hashlib.sha256(str(tid).encode()).hexdigest()[:24])


def _step_tab():
    return os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT


def _step_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _step_exit(inp):
    """The command's exit code: from the failure's own text (PostToolUseFailure), else a code the response carries, else 0."""
    if inp.get("hook_event_name") == "PostToolUseFailure":
        m = STEP_EXIT_RE.search(str(inp.get("error") or ""))
        return int(m.group(1)) if m else 1
    r = inp.get("tool_response")
    for k in ("exit_code", "exitCode", "returncode"):
        if isinstance(r, dict) and isinstance(r.get(k), int) and not isinstance(r.get(k), bool):
            return r[k]
    return 0


def _trk_gh_diff(path):
    """The diff text of a GitHub compare (the diff media type). Raises when GitHub refuses (too large and the like)."""
    if os.environ.get("DATASTASH_NO_NETWORK") == "1" or not shutil.which("gh"):
        raise OSError("no gh here")
    p = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.diff", path], capture_output=True, text=True,
                       timeout=25)
    if p.returncode != 0:
        raise OSError("gh refused")
    return p.stdout


def diff_hash(repo, base, head):
    """sha256 of the sorted "diff --git" and +/- lines of GitHub's compare base...head (no ---/+++ headers, no context, so
    a re-ordered or re-based diff of the same change hashes the same). "" when it can't be told (GitHub's size cap)."""
    try:
        text = _trk_gh_diff(f"repos/{repo}/compare/{base}...{head}")
    except Exception:  # noqa: BLE001
        return ""
    lines = sorted(l for l in text.splitlines() if STEP_LINE_RE.match(l))
    return hashlib.sha256("\n".join(lines).encode("utf-8", "replace")).hexdigest() if lines else ""


def _step_spawn(inp, job):
    """Start the background run with this hook's input and the job (a detached process; nothing waits for it)."""
    p = subprocess.Popen([sys.executable, os.path.realpath(__file__), "step-facts"], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    small = {k: v for k, v in inp.items() if k not in STEP_BIG}  # nothing big goes down the pipe (the hook must not block)
    p.stdin.write(json.dumps({**small, "step_job": job}).encode())
    p.stdin.close()


def step_end(inp):
    """PostToolUse / PostToolUseFailure of a recorded step command: its row gets ended and result "exit <code>"; a merge that
    exited 0 starts the background facts run. Raises on what it can't tell (the hook goes on)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") not in ("PostToolUse", "PostToolUseFailure") \
            or inp.get("tool_name") != "Bash" or not isinstance(inp.get("tool_use_id"), str) or not inp["tool_use_id"]:
        return
    path = _step_run_path(inp["tool_use_id"])
    if not os.path.exists(path):
        return
    kept = read_json(path, {})
    _drop(path)
    agent, key = _helper_agent(inp)
    if agent is None or not isinstance(kept.get("step_id"), str):
        return
    code = _step_exit(inp)
    _helper_post(agent, key, _step_tab(), "step_id", {"step_id": kept["step_id"], "ended": _step_now(), "result": f"exit {code}"})
    if kept.get("step") == "merge" and code == 0 and kept.get("repo") and kept.get("pr"):
        _step_spawn(inp, {"kind": "merge", "step_id": kept["step_id"], "repo": kept["repo"], "pr": kept["pr"]})


def helpers_gone(inp):
    """SessionEnd: this session's helper rows that never stopped end as "gone" (a background run writes them)."""
    sid = this_session(inp)["sid"]
    if not sid:
        return
    ids = []
    for n in os.listdir(STATE):
        if n.startswith(HELPER_PEND):
            kept = read_json(os.path.join(STATE, n), {})
            if kept.get("sid") == sid and not kept.get("tp") and isinstance(kept.get("step_id"), str):
                ids.append(kept["step_id"])
                _drop(os.path.join(STATE, n))
    if ids and _helper_kept(inp):  # the flag is asked in the background run (a flag ask can wait on the network)
        _step_spawn(inp, {"kind": "gone", "step_ids": ids[:50]})


def cmd_step_facts(_args):
    """The background run: one job from step_end, helper_finish or helpers_gone, posted to the step row. Never prints."""
    inp = hook_input()
    job = inp.get("step_job") if isinstance(inp, dict) else None
    agent, key = _helper_agent(inp) if isinstance(job, dict) else (None, None)
    if agent is None:
        return 0
    tab, kind, repo = _step_tab(), job.get("kind"), str(job.get("repo") or "")
    try:
        if kind == "gone":
            if not dogfood_on(HELPER_FEATURE):
                return 0
            for sid_ in job.get("step_ids") or []:
                _helper_post(agent, key, tab, "step_id", {"step_id": sid_, "ended": _step_now(), "result": "gone"})
        elif kind == "trips":  # XLI-1172c: a report check's rows (ids only), posted once the flag is on
            if dogfood_on(HELPER_FEATURE):
                rows = [r for r in job.get("rows") or [] if isinstance(r, dict)][:20]
                if rows:
                    api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                             body={"workbook_id": agent["workbook_id"], "tab": RULE_TRIPS_TAB, "key": "trip", "rows": rows})
        elif kind in ("ask", "decision"):  # XLI-1172d: an owner ask or decision row (the part builds the row)
            owner_post(agent, key, job)
        elif kind == "toolfact":  # XLI-1172e: a tool fact (name, workbook id, tab name)
            motion_fact_post(agent, key, job)
        elif kind == "merge" and re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            pr = _trk_gh([f"repos/{repo}/pulls/{int(job['pr'])}"])
            merged, head = pr.get("merge_commit_sha"), (pr.get("head") or {}).get("sha")
            parent = ((_trk_gh([f"repos/{repo}/commits/{merged}"]).get("parents") or [{}])[0]).get("sha")
            row = {"step_id": job["step_id"], "merged": merged or "", "repo": repo}
            if pr.get("merged") is not True:  # a command that exited 0 without merging records no merged fact
                return 0
            if merged and head and parent:  # head_diff: the PR's head against what main was before it; merged_diff: the merge
                row["head_diff"], row["merged_diff"] = diff_hash(repo, parent, head), diff_hash(repo, parent, merged)
            _helper_post(agent, key, tab, "step_id", row)
        elif kind == "title":  # XLI-1490: one tracker read for the card's title, posted on its step row
            title = trk_one(job.get("card")).get("title") if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}-[0-9]{1,9}", str(job.get("card"))) else None
            if title:
                _helper_post(agent, key, tab, "step_id", {"step_id": job["step_id"], "title": title})
        elif kind == "review" and re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and HELPER_HEAD_RE.fullmatch(str(job.get("head"))):
            base = _trk_gh([f"repos/{repo}"]).get("default_branch")
            _helper_post(agent, key, tab, "step_id", {"step_id": job["step_id"], "diff_hash": diff_hash(repo, base, job["head"])})
    except Exception:  # noqa: BLE001  nothing waits on this run
        pass
    return 0


def _helper_git(path):
    """(head, branch) of the folder the helper last worked in (the last "cwd" of its transcript), 2 s a call; "" when unknown."""
    cwd = ""
    try:
        with open(_jobs_file_ok(path), encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.search(r'"cwd":\s*"((?:[^"\\]|\\.)*)"', line) if '"cwd"' in line else None
                cwd = json.loads('"' + m.group(1) + '"') if m else cwd
    except (OSError, ValueError):
        pass
    out = (_git(cwd, "rev-parse", "HEAD"), _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")) if os.path.isdir(cwd) else ("", "")
    head, branch = out
    return (head if HELPER_HEAD_RE.fullmatch(head) else ""), (branch if branch != "HEAD" and re.fullmatch(r"[\w./-]{1,100}", branch) else "")
