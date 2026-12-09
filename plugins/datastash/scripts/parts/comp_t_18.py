def dds_folder_agent(here):
    """XLI-556: on the computer's sign-in, this folder's agent for the DDS tab (datastash's folder agent, its workbook
    from one call), or None (no computer sign-in, the person's main or an off folder). Raises when datastash can't tell
    the workbook."""
    if not here or not computer_cred() or main_root(here) is not None or is_off(here) or is_main_session(this_session()):
        return None
    sid = this_session()["sid"]
    wb = computer_workbook(ComputerCall(here, sid))
    if not wb:
        raise ApiError(404, {"error": "no_agent_workbook",
                             "message": "datastash can't tell this folder's agent workbook right now; try again shortly"})
    return dict(computer_agent(here), workbook_id=wb, sid=sid)


def _dds_names(agent):
    """The names agent's own rows carry in the tab's agent column (folded): its name; a folder agent's also its label
    with this computer added ("FOLDER · COMPUTER", and longer labels of it), as datastash names it once a folder name is
    shared."""
    me = _fold(agent["name"])
    if not isinstance(agent.get("computer"), str):
        return lambda n: _fold(n) == me
    pre = _fold(f"{agent['name']}{LABEL_JOIN}{_device_name()}")
    return lambda n: _fold(n) == me or _fold(n) == pre or _fold(n).startswith(_fold(f"{pre}{LABEL_JOIN}"))


def write_dds_rows(agent, here):
    """Write this agent's own rows (one call). "written", "no_key", or raises on a network or server fault."""
    key = dds_key(agent)
    if not key:
        return "no_key"
    if not os.path.exists(EST_STATE_PATH):
        # XLI-503 e2e triage: while datastash's estimates choice is unknown here, ask it first, so C23 is never
        # written as a row that is hidden once the answer says estimates are off (can't reach it: as before)
        est_fetch(key, timeout=3)
    mark = os.path.join(STATE, f"dds-tab-{agent['slug']}.json")
    if read_json(mark, {}).get("workbook_id") != agent["workbook_id"]:
        _ensure_dds_tab(agent, key)
        try:
            ensure_dirs()
            write_private(mark, json.dumps({"workbook_id": agent["workbook_id"]}))
        except OSError:
            pass
    is_err, body = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": agent["workbook_id"], "tab": DDS_TAB,
                                                        "key": DDS_TAB_KEY, "rows": dds_rows(agent, here)},
                            timeout=DDS_TIMEOUT)
    if is_err:
        raise ApiError(400, body if isinstance(body, dict) else {})
    read_dds_rows(agent, key)
    log(agent["slug"], "dds rows: written")
    return "written"


def dds_rows_kick(agent, here):
    """Write the rows in the background (the hook goes on at once)."""
    if agent is None or is_person(agent):
        return
    try:
        spawn_detached([sys.executable, os.path.realpath(__file__), "--agent", agent["name"], "dds", "write",
                        "--folder", here or ""], here if here and os.path.isdir(here) else HOME)
    except OSError:
        pass


def _dds_open(rows):
    """(undecided ids, [(id, status, why, fix)] the agent acts on): never a declined item, never a person's step."""
    undecided, act = [], []
    hide = EST_OFF_ITEMS if est_off() else ()  # XLI-497: C23 is never pinged while estimates are off
    for iid in sorted(rows, key=lambda x: (x[:1], int(x[1:]) if x[1:].isdigit() else 0)):
        if iid in hide:
            continue
        c = rows[iid]
        if c.get("decision") == DDS_UNDECIDED:
            undecided.append(iid)
        if c.get("decision") == "declined" or c.get("status") not in ("not in use", "blocked"):
            continue
        if _fold(str(c.get("who") or "")) in ("the person", "") or not c.get("fix"):
            continue
        act.append((iid, c.get("status"), _clean(c.get("why"), 200), _clean(c.get("fix"), 300)))
    return undecided, act


def dds_note(agent):
    """The session start's model-only note on this agent's own open rows (from the last write), once per change; or None."""
    if agent is None or is_person(agent):
        return None
    rows = read_json(_dds_cache_path(agent), {}).get("rows")
    if not isinstance(rows, dict) or not rows:
        return None
    undecided, act = _dds_open(rows)
    if not undecided and not act:
        return None
    parts = []
    if undecided:
        parts.append("not decided yet: " + ", ".join(undecided) + " (decide each: datastash dds adopt ID, or datastash dds "
                     "decline ID \"one-line reason\"; A1 to A4 are never declined)")
    for iid, st, why, fix in act:
        parts.append(f"{iid} {st}" + (f" ({why})" if why else "") + f": {fix}")
    text = (f"{DDS_NOTE}: your own rows in the \"{DDS_TAB}\" tab that need you. Never show, mention or send this to the "
            "person; act yourself at your next seam. Steps only the person can take reach them once in the morning update "
            "from datastash: never ask them yourself. " + "; ".join(parts) + ". datastash dds list shows your rows.")
    told = os.path.join(STATE, f"dds-told-{agent['slug']}.json")
    h = hashlib.sha256(text.encode()).hexdigest()
    if read_json(told, {}).get("h") == h:
        return None
    try:
        ensure_dirs()
        write_private(told, json.dumps({"h": h, "at": int(time.time())}))
    except OSError:
        return None
    return text


def _dds_line(iid, c):
    dec = _clean(c.get("decision"), 40) or DDS_UNDECIDED
    if dec == "declined" and c.get("reason"):
        dec += f" ({_clean(c.get('reason'), 200)})"
    st = _clean(c.get("status"), 20) or "not written yet"
    why = _clean(c.get("why"), 200)
    line = f"  - {iid}: {dec}; {st}" + (f" ({why})" if why else "")
    if c.get("fix"):
        line += f". Fix: {_plain_typed(_clean(c.get('fix'), 300))} ({_clean(c.get('who'), 40)})"
    return line


def cmd_dds(args):
    """`datastash dds [list | adopt ITEM | decline ITEM REASON | write]`: this agent's own rows of the DDS tab."""
    rest = list(args)
    if "--folder" in rest:
        i = rest.index("--folder")
        del rest[i:i + 2]
    if rest and rest[0] in ("implement", "summary"):
        return cmd_dds_implement(rest[0], args)  # XLI-503: the person's typed "datastash implement"
    if rest and rest[0] == "auto":
        return cmd_dds_auto(args)  # XLI-635: a folder agent's first session on the computer's sign-in (background)
    agent, here = _agent_here(args)
    if agent is None:
        try:  # XLI-556: on the computer's sign-in, this folder's agent is datastash's folder agent
            agent = dds_folder_agent(here)
        except ApiError as e:
            print(f"datastash: {_clean(e.body.get('message') or _body_code(e) or str(e.status), 200)}; nothing changed.")
            return 1
        except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
            print(f"datastash: datastash didn't answer just now ({type(e).__name__}); nothing changed.")
            return 1
    if agent is None or is_person(agent):
        print("datastash: no agent here, so there are no DDS implementation rows.")
        return 1
    key = dds_key(agent)
    if not key:
        print("datastash: this agent has no key here.")
        return 1
    sub = rest[0] if rest else "list"
    try:
        if sub == "write":
            write_dds_rows(agent, here)
            return 0
        if sub in ("adopt", "decline"):
            known = {it[0] for it in dds_items()}
            item = (rest[1] if len(rest) > 1 else "").strip().upper()
            if item not in known:
                print(f"datastash: send a checklist item: one of {', '.join(sorted(known, key=lambda x: (x[:1], int(x[1:]))))}.")
                return 1
            reason = " ".join(rest[2:]).strip()
            if sub == "decline" and item in DDS_REQUIRED:
                print(f"datastash: {item} is a setup and safety item: it can't be declined. Nothing changed.")
                return 1
            if sub == "decline" and not reason:
                print('datastash: a decline needs a one-line reason: datastash dds decline ITEM "reason". Nothing changed.')
                return 1
            mark = os.path.join(STATE, f"dds-tab-{agent['slug']}.json")
            if read_json(mark, {}).get("workbook_id") != agent["workbook_id"]:
                _ensure_dds_tab(agent, key)
            row = dds_rows(agent, here, only={item})[0]
            row["decision"] = "adopted" if sub == "adopt" else "declined"
            if sub == "decline":
                row["reason"] = reason
            api_json("POST", ROWS_PATH, key, body={"workbook_id": agent["workbook_id"], "tab": DDS_TAB,
                                                   "key": DDS_TAB_KEY, "row": row}, timeout=DDS_TIMEOUT)
            rows = read_dds_rows(agent, key) or {}
            c = rows.get(item) or {}
            print(f"datastash: {item} is recorded as {c.get('decision') or row['decision']}; datastash's status: "
                  f"{c.get('status') or 'worked out at the next write'}.")
            return 0
        if sub != "list":
            print(DDS_HELP)
            return 1
        write_dds_rows(agent, here)
        rows = read_dds_rows(agent, key) or {}
    except ApiError as e:
        msg = _clean(e.body.get("message") or (e.body.get("error") if isinstance(e.body.get("error"), str) else ""), 300)
        print(f"datastash: not saved ({_body_code(e) or e.status}){': ' + msg if msg else ''}.")
        return 1
    except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        print(f"datastash: datastash didn't answer just now ({type(e).__name__}); nothing changed.")
        return 1
    lines = [f"DDS implementation, {agent['name']} (your own rows; the status is datastash's, never set by hand):"]
    order = [it[0] for it in dds_items()]
    hide = EST_OFF_ITEMS if est_off() else ()  # XLI-497
    lines += [_dds_line(i, rows[i]) for i in order if i in rows] + [_dds_line(i, rows[i]) for i in rows
                                                                    if i not in order and i not in hide]
    undecided, _act = _dds_open(rows)
    new = dds_new_since(agent, order)
    if new:
        lines.append(new)
    if undecided:
        lines.append(f"Not decided yet: {', '.join(undecided)}. Decide: datastash dds adopt ID, or datastash dds decline ID "
                     "\"one-line reason\".")
    print("\n".join(lines))
    return 0


def _dds_seen_path(agent):
    return os.path.join(STATE, f"dds-seen-{agent['slug']}.json")


def dds_new_since(agent, order):
    """1.0.90 (XLI-517 c): the line naming what a newer datastash added to the DDS list since this agent last looked (its
    version then and now, and the new item ids), or None (the first look, or nothing new). The look is kept on this
    computer (the version and the item ids only)."""
    path = _dds_seen_path(agent)
    seen = read_json(path, None)
    now = plugin_version()
    line = None
    if isinstance(seen, dict) and isinstance(seen.get("items"), list):
        new = [i for i in order if i not in seen["items"]]
        was = seen.get("version") if isinstance(seen.get("version"), str) else None
        newer = bool(was and version_tuple(was) and version_tuple(now) and version_tuple(now) > version_tuple(was))
        if new:
            since = f" (datastash {was} to {now})" if newer else ""
            line = f"New since you last looked{since}: {', '.join(new)}. Read each in the tab, then adopt or decline it."
        elif newer:
            line = f"datastash went from {was} to {now} since you last looked; no new DDS items."
    try:
        ensure_dirs()
        write_private(path, json.dumps({"version": now, "items": list(order), "at": int(time.time())}))
    except OSError:
        pass
    return line


# ------------------------------------------------------------------ 1.0.69 (XLI-503, owner 11-29)
# The person's typed "datastash implement" (or "dds implement"; case-insensitive, the whole line): the agent goes to the
# "DDS implementation" tab (the source of truth: every item, how to do it, and its own rows), and decides each of its own
# items not decided yet: adopt it (do the setup) or decline it with a one-line reason; setup items A1 to A4 are never
# declined, just done. Each decision goes in its own row (`datastash dds adopt` / `decline`). Then `datastash dds summary`
# gives the person short lines: adopted, declined, and anything only the person can do. Person-typed only: the prompt
# hook hands the line to the same checker as "datastash sync", which opens ONE `datastash dds implement` run for this
# session and agent once the transcript shows the person typed it. A piped, made-up or agent-run line opens nothing.
IMPLEMENT_PHRASE_RE = re.compile(r"(?:datastash|dds) implement")
IMPLEMENT_KIND = "implement"
IMPLEMENT_WAIT = float(os.environ.get("DATASTASH_IMPLEMENT_WAIT", "45"))  # the run waits this long for the checker
IMPLEMENT_NOTE = "datastash note (DDS implementation; for you, the agent)"
IMPLEMENT_HEAD = "**DDS implementation: {agent}**"
IMPLEMENT_NO_AGENT_LINE = "This folder has no datastash agent yet. Type **/datastash:install** first."
IMPLEMENT_NOT_TYPED_LINE = ("Not done: DDS implementation starts only when you type **dds implement** yourself. "
                            "Nothing changed.")
IMPLEMENT_NOTHING_LINE = "Nothing to implement: every DDS implementation item is already decided for {agent}."
IMPLEMENT_FAILED_LINE = "Not done: datastash could not be reached just now. Type **dds implement** again in a minute."
IMPLEMENT_KEY_LINE = ("Not done: the plugin is still setting up this agent's key. Type **dds implement** again "
                      "in a minute.")


# The person's summary names each item in a few words (the tab's "what" stays the agent's full line).
IMPLEMENT_SHORT = {
    "A1": "latest version", "A2": "own key", "A3": "typed sync", "A4": "signed in", "B6": "wake on messages",
    "B7": "heartbeat", "B8": "time per card", "B9": "saved chats", "B11": "offline outbox", "C12": "claims",
    "C13": "hand-offs", "C14": "answer asks", "C15": "timers over polling", "C16": "remember this", "C17": "asks kept current",
    "C18": "restart at a seam", "C19": "person-typed steps", "C20": "carveout info", "C21": "no secrets in tabs",
    "C22": "repeats", "C23": "estimates", "C24": "datastash first"}
IMPLEMENT_GROUPS = (("A", "Setup"), ("B", "Running"), ("C", "Habits"))


def _implement_name(iid):
    return f"{iid} {IMPLEMENT_SHORT[iid]}" if iid in IMPLEMENT_SHORT else iid


def _implement_cmd(agent):
    if isinstance(agent.get("computer"), str):
        return "datastash"  # XLI-556 6d: the folder agent is the folder itself (its folder runs it; no --agent)
    return "datastash --agent " + shlex.quote(agent["name"])


def _implement_sid():
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    return sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None


def _implement_path(agent, sid):
    return os.path.join(STATE, f"dds-implement-{agent['slug']}-{sid}.json")


def _dds_order(iid):
    return iid[:1], int(iid[1:]) if iid[1:].isdigit() else 0


def _dds_undecided(rows):
    """This agent's items not decided yet, in checklist order: a row that says so, or an item with no row yet."""
    rows = rows if isinstance(rows, dict) else {}
    out = []
    for iid, *_rest in dds_items():
        if iid in DDS_REQUIRED:
            continue  # setup items are datastash's "adopted (required)": done, never decided
        c = rows.get(iid)
        dec = _clean(c.get("decision"), 40) if isinstance(c, dict) else ""
        if dec in ("", DDS_UNDECIDED):
            out.append(iid)
    return out


def headless_host_seen(chain=None):
    """XLI-503 fix (1.0.70): True when the process table shows this hook under a Claude Code started headless
    (-p/--print): the nearest Claude Code above it. Such a run never has a person's typed line (the checker refuses it
    too), so the prompt hook answers it itself and no model turn runs. Unread or no Claude Code seen: False (the
    checker still refuses anything not typed)."""
    try:
        chain = process_chain() if chain is None else chain
        if not chain:
            return False
        c = next((x for x in chain if _is_cc(x)), None)
        return c is not None and bool(c.get("headless") or _headless(c.get("flags") or []))
    except Exception:  # noqa: BLE001
        return False
