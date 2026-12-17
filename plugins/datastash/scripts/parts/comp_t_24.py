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
             "{card}": re.compile(r"[A-Za-z]{2,10}-\d{1,7}")}
CMD_READ_LINE = ("datastash: this command is a recorded step ({step}). Run one step per command, with the PR number, the full "
                 "40-character sha or the card id written out in it (no variable). It was not run.")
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
                elif "$" in w or "`" in w or (p == "{head}" and re.fullmatch(r"[0-9a-f]{7,39}", w)):
                    got[p] = None
                else:
                    break
            else:
                hits.append((step, repo, got, sets))
                break
    return hits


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
    if not hits or not _helper_kept(inp):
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
        if sets.get("DDS_EXEMPT"):
            row["exempt"] = sets["DDS_EXEMPT"]  # as given: the workbook's rules judge it, never the plugin
        res = _helper_post(agent, key, os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "step_id", row)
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
    if got.get("{head}"):
        write_private(last, json.dumps({"head": head}))
    return None
