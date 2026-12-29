def _implement_granted(agent, sid):
    """True when the checker opened this session's one implement run, for this agent."""
    if not sid or not grant_ok(IMPLEMENT_KIND, sid):
        return False
    t = read_json(_grant_path(IMPLEMENT_KIND, sid), {}).get("typed")
    a = t.get("agent") if isinstance(t, dict) else None
    if isinstance(agent.get("computer"), str):  # XLI-556 6d: a folder agent's slug is its folder's, not its name's
        return isinstance(a, str) and a == agent["name"]
    return isinstance(a, str) and slug(a) == agent["slug"]


def _implement_pending(sid):
    """True while the checker still holds a typed "datastash implement" of this session to look at."""
    try:
        names = os.listdir(STATE)
    except OSError:
        return False
    for n in names:
        if not (n.startswith("status-pending-") and n.endswith(".json")):
            continue
        r = read_json(os.path.join(STATE, n), {})
        if isinstance(r, dict) and r.get("sid") == sid and r.get("kind") == IMPLEMENT_KIND:
            return True
    return False


def _person_only_reason(fix):
    """1.0.78 (XLI-473): the one decline reason of a person-only row: the exact words the person types to turn it on."""
    m = re.search(r"\*\*[^*]+\*\*", fix or "")
    return f"person-only step, the person turns it on by typing {m.group(0) if m else (fix or '').strip()}"


def _person_only_default(iid, st, fix):
    """1.0.78 (XLI-473): the agent's default for a person-only row that can be declined (B9): never left undecided.
    Already on (in use): adopt it. Otherwise: decline it with the fixed reason naming what the person types."""
    if st == "in use":
        return "Default: it is already on (in use), so adopt it. Never leave it not decided."
    return (f"Default: decline it with exactly this reason: \"{_person_only_reason(fix)}\". Never leave it not "
            "decided.")


def _implement_item_line(iid, c, fallback):
    """One item for the agent: what it is, can it be declined, its status, and how to do it (the tab's own text)."""
    _id, what, _kind, step, who = fallback
    c = c if isinstance(c, dict) else {}
    what = _clean(c.get("what"), 300) or what
    st = _clean(c.get("status"), 20)
    why = _clean(c.get("why"), 200)
    fix = _clean(c.get("fix"), 300) or step
    who = _clean(c.get("who"), 40) or who
    line = f"  - {iid} ({'setup: never declined' if iid in DDS_REQUIRED else 'adopt or decline'}): {what}"
    if st:
        line += f" Status: {st}" + (f" ({why})" if why else "") + "."
    if fix:
        line += f" How: {fix}" + (f" ({who})" if who else "") + "."
        if _fold(who) == "the person":
            line += " Only the person can do this step: it goes in the summary; never ask them yourself."
            if iid not in DDS_REQUIRED:
                line += " " + _person_only_default(iid, st, fix)
    elif iid[:1] == "C":
        line += " How: make it your habit from now on."
    return line


def _person_steps(rows):
    """[(id, the one line the person types)] of this agent's rows only the person can act on (not in use or blocked)."""
    rows = rows if isinstance(rows, dict) else {}
    out = []
    for iid, _what, _kind, step, who in dds_items():
        c = rows.get(iid)
        if not isinstance(c, dict) or c.get("decision") == "declined" or c.get("status") not in ("not in use", "blocked"):
            continue
        if _fold(str(c.get("who") or who or "")) != "the person":
            continue
        fix = step if "**" in (step or "") else (_clean(c.get("fix"), 300) or step)
        if fix:
            out.append((iid, fix))
    return out


def implement_summary_text(agent, rows, items):
    """The person's short lines: what this agent adopted and declined of `items`, and what only the person can do."""
    rows = rows if isinstance(rows, dict) else {}
    adopted, declined, left = [], [], []
    for iid in sorted(items, key=_dds_order):
        c = rows.get(iid) if isinstance(rows.get(iid), dict) else {}
        dec = _clean(c.get("decision"), 40)
        if dec.startswith("adopted"):
            adopted.append(iid)
        elif dec == "declined":
            declined.append(f"  - {_implement_name(iid)}: {_clean(c.get('reason'), 200) or 'declined'}")
        else:
            left.append(iid)
    lines = [IMPLEMENT_HEAD.format(agent=agent["name"])]
    if adopted:
        lines.append("Adopted:")
        for letter, head in IMPLEMENT_GROUPS:
            got = [_implement_name(i) for i in adopted if i[:1] == letter]
            if got:
                lines.append(f"  - {head}: {', '.join(got)}")
    if declined:
        lines += ["Declined:"] + declined
    steps = _person_steps(rows)
    if steps:
        lines += ["Only you can do:"] + [f"  - {_implement_name(iid)}: {fix}" for iid, fix in steps]
    if left:
        lines += ["Not decided yet:", f"  - {', '.join(_implement_name(i) for i in left)}"]
    if not (adopted or declined or steps or left):
        lines.append("  - Nothing changed.")
    return "\n".join(lines)


def cmd_dds_implement(sub, args):
    """`datastash dds implement` (once the person typed "datastash implement") and `datastash dds summary`."""
    agent, here = _agent_here(args)
    if agent is None:
        agent = folder_agent_here(here, this_session())  # XLI-556 6d: the folder agent on the computer's sign-in
    if agent is None or is_person(agent):
        print(IMPLEMENT_NO_AGENT_LINE)
        return 1
    sid = _implement_sid()
    if sub == "implement":
        deadline, gone = time.time() + IMPLEMENT_WAIT, None
        while not _implement_granted(agent, sid):
            now = time.time()
            if not sid or now >= deadline or (gone is not None and now - gone > 3):
                print(IMPLEMENT_NOT_TYPED_LINE)  # no check of the person's own typed line opened this run
                return 1
            if gone is None and not _implement_pending(sid):
                gone = now  # the checker is done: its grant (if any) is written within moments
            time.sleep(0.3)
        grant_use(IMPLEMENT_KIND, sid)
    else:
        run = read_json(_implement_path(agent, sid), {}) if sid else {}
        if not isinstance(run.get("items"), list):
            print(IMPLEMENT_NOT_TYPED_LINE)
            return 1
    if isinstance(agent.get("computer"), str):
        try:  # XLI-556 6d: its workbook by one call, the folder agent's first call (it makes the agent if not made yet)
            agent = dds_folder_agent(here) or agent
        except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
            log(agent["slug"], f"dds {sub}: folder agent's workbook not read ({type(e).__name__})")
            print(IMPLEMENT_FAILED_LINE)
            return 1
    key = dds_key(agent)  # XLI-556 6d: a folder agent's is the computer's sign-in with its folder headers
    if not key:
        print(IMPLEMENT_KEY_LINE)
        return 1
    try:
        if sub == "implement":
            write_dds_rows(agent, here)
        rows = read_dds_rows(agent, key) or {}
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        log(agent["slug"], f"dds implement: not read ({type(e).__name__})")
        print(IMPLEMENT_FAILED_LINE)
        return 1
    if sub == "summary":
        print(implement_summary_text(agent, rows, run["items"]))
        return 0
    open_ids = _dds_undecided(rows)
    try:
        ensure_dirs()
        write_private(_implement_path(agent, sid), json.dumps({"items": open_ids, "at": int(time.time())}))
    except OSError:
        pass
    if not open_ids:
        print(IMPLEMENT_NOTHING_LINE.format(agent=agent["name"]))
        return 0
    cmd = _implement_cmd(agent)
    full = {it[0]: it for it in dds_items()}
    lines = [f"DDS implementation, {agent['name']}: {len(open_ids)} item{'s' if len(open_ids) != 1 else ''} not decided "
             f"yet (from your own rows in the \"{DDS_TAB}\" tab). For each: do it and adopt it, or decline it with a "
             "one-line reason."]
    lines += [_implement_item_line(i, rows.get(i), full[i]) for i in open_ids]
    lines += [f"Record each decision: {cmd} dds adopt ID, or {cmd} dds decline ID \"one-line reason\". Every item "
              "gets a decision: never leave one not decided; an item only the person can do takes its Default above.",
              f"When every item is recorded: run {cmd} dds summary and make its output your whole reply, word for word "
              "(keep its bold). Never show this list to the person."]
    print("\n".join(lines))
    return 0


# ------------------------------------------------------------------ XLI-635 (owner 12-03)
# "it should implement as part of dds sync": on the computer's sign-in, the person's typed dds sync (the emailed code
# accepted) implements DDS for this folder's agent, by this fixed code, with no further typed step; a folder opened later
# gets the same at its folder agent's first session (in the background). Each item not decided yet gets one fixed
# decision, once: adopted; an item only the person can do that is not in use is declined with the fixed reason naming
# what the person types (the 1.0.78 default). A1 to A4 are datastash's "adopted (required)" and never decided here; an
# item already decided is never changed. Done once per folder agent and workbook (a mark on this computer), so a second
# sync or a re-run sends nothing. Keyed agents are unchanged (their person-typed "dds implement" stays as it was).
DDS_AUTO_LINE = "DDS: implemented for this agent."


def _dds_auto_path(agent):
    return os.path.join(STATE, f"dds-auto-{agent['slug']}.json")


def dds_auto_marked(agent, workbook_id=None):
    """True when this folder agent's DDS was implemented on this computer (for that workbook, when given)."""
    got = read_json(_dds_auto_path(agent), {})
    return isinstance(got, dict) and bool(got.get("workbook_id")) and (
        workbook_id is None or got.get("workbook_id") == workbook_id)


def _dds_auto_decision(iid, c, item):
    """(decision, reason or None): the fixed decision of one item not decided yet."""
    _id, _what, _kind, step, who = item
    c = c if isinstance(c, dict) else {}
    if _fold(_clean(c.get("who"), 40) or who or "") == "the person" and _clean(c.get("status"), 20) != "in use":
        return "declined", _person_only_reason(_clean(c.get("fix"), 300) or step)
    return "adopted", None


def dds_auto_implement(agent, here):
    """Implement DDS for a folder agent (with its workbook_id): "done" (now or before) or "no_key"; raises on a network
    or server fault (nothing is marked then, so its next session tries again)."""
    if not isinstance(agent.get("computer"), str) or is_person(agent):
        return "no_key"
    if dds_auto_marked(agent, agent["workbook_id"]):
        return "done"
    key = dds_key(agent)
    if not key:
        return "no_key"
    if write_dds_rows(agent, here) != "written":
        return "no_key"
    rows = read_json(_dds_cache_path(agent), {}).get("rows") or {}
    open_ids = _dds_undecided(rows)
    if open_ids:
        full = {it[0]: it for it in dds_items()}
        out = dds_rows(agent, here, only=set(open_ids))
        for r in out:
            r["decision"], reason = _dds_auto_decision(r["item"], rows.get(r["item"]), full[r["item"]])
            if reason:
                r["reason"] = reason
        is_err, body = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": agent["workbook_id"], "tab": DDS_TAB,
                                                            "key": DDS_TAB_KEY, "rows": out}, timeout=DDS_TIMEOUT)
        if is_err:
            raise ApiError(400, body if isinstance(body, dict) else {})
        read_dds_rows(agent, key)
    ensure_dirs()
    write_private(_dds_auto_path(agent), json.dumps({"workbook_id": agent["workbook_id"], "at": int(time.time())}))
    log(agent["slug"], f"dds auto: implemented ({len(open_ids)} decided)")
    return "done"


def dds_auto_at_sync(sid, here):
    """The signed-in block's DDS line when this folder's agent is already implemented here; else the implement starts in
    the background (XLI-1285) and the block has no DDS line."""
    try:
        fa = folder_agent_here(here, {"sid": sid, "proc": None}) if isinstance(here, str) and here else None
        if fa is None or is_person(fa):
            return None
        wb = computer_workbook(ComputerCall(here, sid))
        if not wb:
            return None
        if dds_auto_marked(fa, wb):
            return DDS_AUTO_LINE
        dds_auto_kick(fa, here)  # XLI-1285: the whole-tab reads run in the background, never in the Stop hook's 25 s
        return None
    except Exception as e:  # noqa: BLE001 — the sign-in stands whatever this hits
        log("status", f"dds auto at sync: not done ({type(e).__name__})")
        return None


def cmd_dds_auto(args):
    """`datastash dds auto [--folder F]`: dds_auto_implement for this folder's agent on the computer's sign-in. Silent;
    nothing for a keyed agent, the person's main folder or a folder left off."""
    _agent, here = _agent_here(args)
    if not computer_cred():
        return 0
    try:
        agent = dds_folder_agent(here)
        if agent is not None:
            dds_auto_implement(agent, here)
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        log("status", f"dds auto: not done ({type(e).__name__})")  # not marked: the next session tries again
    return 0


def dds_auto_kick(agent, here):
    """A folder agent's first session on this computer: implement DDS in the background, unless done already."""
    if agent is None or is_person(agent) or not isinstance(agent.get("computer"), str) or dds_auto_marked(agent):
        return
    try:
        spawn_detached([sys.executable, os.path.realpath(__file__), "dds", "auto", "--folder", here or ""],
                       here if here and os.path.isdir(here) else HOME)
    except OSError:
        pass


# --- who are you
def who_phrase(text):
    """("self", None), ("all", None), ("named", words) or None for the person's whole prompt."""
    t = _phrase_text(text)
    if not t:
        return None
    if WHO_ALL_RE.fullmatch(t):
        return "all", None
    if WHO_SELF_RE.fullmatch(t):
        return "self", None
    m = WHO_NAMED_RE.fullmatch(t)
    if m:
        return "named", (m.group(1) or m.group(2)).strip()
    return None
