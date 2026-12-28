# XLI-1172c (XLI-1172 cut 2 card C, behind dogfood_on("process-steps")): the text checks. The checks are DATA: scripts/
# process-rules.json "text_checks" [{id, on, kind, words, regex, when, unless, need, header, say}] and "text_facts"; the code
# knows only the kinds ("text": a word or regex hit, "need": lines that must all be there, "spacer": a header line with a
# neighbour that is not blank, "fence": a fenced block shown with no drafts-file write this turn) and the places the text
# comes from ("card-create", "card-comment" from linear-card or a card connector, "inbox", "memory" (a NEW note), "helper"
# (the Agent brief), "report" (Stop and SubagentStop, already shown: flag only, never a block)). The text is read and matched
# ON THIS COMPUTER; only rule id, card, place, time and flag or block leave, as one "Rule trips" row. A rule blocks only when
# its id is on the hardened list (comp_t_25; ships empty), and never from a report. Anything it can't tell lets the call go on.
TEXT_CAP = 100000
TEXT_FILE_CAP = 65536
TEXT_PLACES = ("card-create", "card-comment", "inbox", "memory", "helper", "report")
TEXT_KINDS = ("text", "need", "spacer", "fence")
TEXT_MARK = "text-mark-"
TEXT_FACT_TAB = "Card text facts"
TEXT_WHAT = {"helper": "Not started.", "report": "", "memory": "Not saved.", "inbox": "Not sent."}


def _text_file():
    """The shipped file's dict; {} when missing or bad (nothing is checked)."""
    try:
        with open(PROCESS_RULES_PATH, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _text_rx(pats, words=()):
    out = []
    for p in list(pats or []) + [r"\b" + r"\s+".join(re.escape(x) for x in w.split()) + r"\b" for w in words or []
                                 if isinstance(w, str) and w.strip()]:
        try:
            out.append(re.compile(p, re.I | re.M))
        except (re.error, TypeError):
            pass
    return out


def _text_hit(c, text, event):
    """True when check c trips on text."""
    kind = c.get("kind", "text")
    if kind == "need":
        return any(not r.search(text) for r in _text_rx(c.get("need")))
    if kind == "spacer":
        heads = _text_rx([c.get("header")] if c.get("header") else [])
        lines = text.splitlines()
        return bool(heads) and any(heads[0].search(l) and ((i and lines[i - 1].strip()) or (i + 1 < len(lines) and lines[i + 1].strip()))
                                   for i, l in enumerate(lines))
    if kind == "fence":
        return event == "Stop" and bool(re.search(r"^[ \t]*```", text, re.M))
    pats = _text_rx(c.get("regex"), c.get("words"))
    base = any(r.search(text) for r in pats) if (c.get("regex") or c.get("words")) else True
    return base and all(r.search(text) for r in _text_rx(c.get("when"))) and not any(r.search(text) for r in _text_rx(c.get("unless")))


def _text_words(cmd):
    """(place, text, card) of a linear-card create, update or comment in a shell line: its words, a --description-file
    (64 KB at most) and any heredoc body; None for any other command."""
    for _sets, words in _cmd_runs(cmd):
        if os.path.basename(words[0]) != "linear-card" or len(words) < 2 or words[1] not in ("create", "update", "comment"):
            continue
        verb, args, parts, desc, i = words[1], words[2:], [], False, 0
        card = held_card(args[0]) if verb != "create" and args else None
        while i < len(args):
            a, nxt = args[i], args[i + 1] if i + 1 < len(args) else ""
            name, _eq, val = a.partition("=")
            if name in ("--title", "--description", "--description-file"):
                val = val if _eq else nxt
                i += 0 if _eq else 1
                desc = desc or name != "--title"
                if name == "--description-file":
                    try:
                        with open(os.path.expanduser(val), encoding="utf-8", errors="replace") as f:
                            val = f.read(TEXT_FILE_CAP)
                    except OSError:
                        val = ""
                parts.append(val)
            elif verb == "comment" and i and not a.startswith("--"):
                parts.append(a)
            i += 1
        parts += [m.group(0) for m in CMD_HEREDOC_RE.finditer(cmd)]
        if verb == "update" and not desc:
            return None
        return ("card-comment" if verb == "comment" else "card-create"), "\n".join(parts)[:TEXT_CAP], card, (verb, desc)
    return None


def _text_sources(inp, checks):
    """[(place, text, card, extra)] of what this PreToolUse or Stop call is about to say."""
    ev, name, ti = inp.get("hook_event_name"), str(inp.get("tool_name") or ""), inp.get("tool_input")
    ti = ti if isinstance(ti, dict) else {}
    src, data = [], _text_file()
    if ev in ("Stop", "SubagentStop"):
        t = inp.get("last_assistant_message")
        return [("report", t[:TEXT_CAP], None, None)] if isinstance(t, str) and t.strip() else []
    if ev != "PreToolUse":
        return []
    if name == "Bash" and isinstance(ti.get("command"), str) and "linear-card" in ti["command"]:
        got = _text_words(ti["command"])
        src += [got] if got else []
    elif name in SPAWN_TOOLS and isinstance(ti.get("prompt"), str):
        m = HELPER_STEP_RE.search(ti["prompt"])
        src.append(("helper", ti["prompt"][:TEXT_CAP], held_card(m.group(1)) if m else None, None))
    elif name.endswith("__ledger_inbox_send"):
        src.append(("inbox", "\n".join(str(ti.get(k)) for k in ("subject", "body", "text") if isinstance(ti.get(k), str))[:TEXT_CAP], None, None))
    elif name == "Write" and isinstance(ti.get("file_path"), str) and isinstance(ti.get("content"), str):
        path = ti["file_path"]
        if re.search(r"/memory/[^/]+\.md$", path) and os.path.basename(path) != "MEMORY.md" and not os.path.exists(path):
            src.append(("memory", ti["content"][:TEXT_CAP], None, None))
    else:
        for place, rx in (data.get("card_tools") or {}).items():
            try:
                if place in TEXT_PLACES and re.search(rx, name):
                    text = "\n".join(str(ti.get(k)) for k in ("title", "summary", "body", "commentBody", "description") if isinstance(ti.get(k), str))
                    src.append((place, text[:TEXT_CAP], held_card(str(ti.get("id") or ti.get("issueId") or ti.get("issueIdOrKey") or "")), (None, "description" in ti)))
            except (re.error, TypeError):
                pass
    return src


def _text_mark(inp, checks):
    """A Write to a folder a fence check names as its drafts folder leaves a local mark for this session's turn."""
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    path = ti.get("file_path")
    if inp.get("tool_name") == "Write" and isinstance(path, str):
        for c in checks:
            try:
                if c.get("kind") == "fence" and c.get("mark") and re.search(c["mark"], path):
                    ensure_dirs()
                    write_private(os.path.join(STATE, TEXT_MARK + (this_session(inp)["sid"] or "none")), "1")
            except (re.error, TypeError):
                pass


def _text_facts(extra, text, card):
    """The plan-section count rows of a card create or update with a description (only the count leaves)."""
    rows = []
    if not (extra and extra[1] and card):
        return rows
    for f in _text_file().get("text_facts") or []:
        try:
            n = len({m.group(1).lower() for m in re.finditer(f["regex"], text, re.M | re.I)})
            rows.append((f["tab"], {"card": card, f["field"]: min(n, int(f.get("max") or 10)), "at": _step_now()}))
        except (re.error, KeyError, TypeError, ValueError):
            pass
    return rows


def _text_trips(inp, sources, checks, event):
    """[(rule id, place, card, check)] for every check that trips on a source (one per rule id and place)."""
    trips = []
    for place, text, card, _x in sources:
        for c in checks:
            cid = c.get("id")
            if isinstance(cid, str) and RULE_NAME_RE.fullmatch(cid + ":") and place in (c.get("on") or []) \
                    and c.get("kind", "text") in TEXT_KINDS and _text_hit(c, text, event) \
                    and not any(t[0] == cid and t[1] == place for t in trips):
                trips.append((cid, place, card or held_card(text[:2000]) or "", c))
    return trips


def _text_rows(trips, tid, hard):
    now = _step_now()
    return [{"trip": f"{tid}:{r}:{place}", "rule_id": r, "card": card, "on": place, "at": now,
             "outcome": "block" if _text_blocks(r, place, c, hard) else "flag"} for r, place, card, c in trips]


def _text_blocks(rid, place, check, hard):
    """True when a trip blocks: the id is hardened, it is not a report, and the check is not data-marked never_block."""
    return rid in hard and place != "report" and not check.get("never_block")


def text_gate(inp):
    """PreToolUse: the deny when a HARDENED rule's text check trips on card text, an inbox message, a new memory note or a helper
    brief, else None (a flag-mode trip writes one Rule trips row and the call goes on). Never raises into the hook's answer."""
    try:
        if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse":
            return None
        checks = [c for c in _text_file().get("text_checks") or [] if isinstance(c, dict)]
        if not checks:
            return None
        _text_mark(inp, checks)
        sources = _text_sources(inp, checks)
        trips = _text_trips(inp, sources, checks, "PreToolUse")
        facts = [f for s in sources for f in _text_facts(s[3], s[1], s[2])]
        if not (trips or facts) or not _helper_kept(inp) or not dogfood_on(HELPER_FEATURE):
            return None
        agent, key = _helper_agent(inp)
        if agent is None:
            return None
        try:
            hard = hardened_ids()
        except Exception:  # noqa: BLE001  can't tell which are hardened: nothing blocks
            hard = frozenset()
        tid = str(inp.get("tool_use_id") or this_session(inp)["sid"] or "none")
        for tab, key_col, rows in ([(RULE_TRIPS_TAB, "trip", _text_rows(trips, tid, hard))] if trips else []) \
                + [(f[0], "card", [f[1]]) for f in facts]:
            try:
                api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                         body={"workbook_id": agent["workbook_id"], "tab": tab, "key": key_col, "rows": rows})
            except Exception:  # noqa: BLE001  a row that can't be written never changes the answer
                pass
        stop = next((t for t in trips if _text_blocks(t[0], t[1], t[3], hard)), None)
        if stop is None:
            return None
        line = RULE_BLOCK_LINE.format(rule=_clean(f"{stop[0]}: {stop[3].get('label') or ''}".rstrip(": "), 120),
                                      reason=_clean(stop[3].get("say") or "this text breaks the rule", 300),
                                      what=TEXT_WHAT.get(stop[1], "Not run."))
        return _cmd_deny(line)
    except Exception:  # noqa: BLE001
        return None


def report_check(inp):
    """Stop and SubagentStop: the last message's report checks (flag only, never a block). The match is local; a trip goes to
    a background run (kind "trips") that asks the flag and writes the row. Fence checks end this turn's drafts mark."""
    try:
        if not isinstance(inp, dict) or inp.get("hook_event_name") not in ("Stop", "SubagentStop"):
            return
        ev = inp["hook_event_name"]
        checks = [c for c in _text_file().get("text_checks") or [] if isinstance(c, dict)]
        mark = os.path.join(STATE, TEXT_MARK + (this_session(inp)["sid"] or "none"))
        marked = os.path.exists(mark)
        if ev == "Stop" and marked:
            _drop(mark)
        if not checks or not _helper_kept(inp):
            return
        if marked:
            checks = [c for c in checks if c.get("kind") != "fence"]
        trips = _text_trips(inp, _text_sources(inp, checks), checks, ev)
        if trips:
            _step_spawn(inp, {"kind": "trips", "rows": _text_rows(trips, f"{this_session(inp)['sid'] or 'none'}-{int(time.time())}", frozenset())})
    except Exception:  # noqa: BLE001
        pass
