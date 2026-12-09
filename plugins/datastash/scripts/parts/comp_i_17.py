def write_setup_row(agent, here):
    """Write this agent's own Setup row. Returns "written", "no_key" or raises on a network or server fault."""
    key = dds_key(agent)  # XLI-576: a folder agent's is the computer's sign-in with its folder headers
    if not key:
        return "no_key"
    aid = None
    if isinstance(agent.get("computer"), str):  # XLI-605: a folder agent's row is keyed by its datastash id
        ident = folder_identity(agent)
        if ident is None:  # never a label or the bare folder name: nothing is written
            raise ApiError(404, {"error": "no_identity", "message": "datastash can't tell this folder's agent right now"})
        aid, label = ident
        agent = dict(agent, name=label)
    rows = read_setup_rows(key, agent["workbook_id"])
    if rows is None:
        _ensure_setup_tab(agent, key)
        rows = read_setup_rows(key, agent["workbook_id"]) or {}
    _share_setup_tab(agent, key)
    habits = habit_check(agent, key)  # 1.0.38 (XLI-436): which habits this agent has not used
    cells = setup_row_cells(agent, here, habits=habits)
    if aid is None:
        row = merge_setup_row(rows.get(agent["name"].strip().casefold()), cells)
    else:  # its own row by id (old bare-name rows are left alone); the label is shown, refreshed on each write
        old = next((r for r in rows.values() if str(r.get(SETUP_AGENT_ID) or "").strip().lower() == aid), None)
        row = dict(merge_setup_row(old, cells), agent=agent["name"])
        row[SETUP_AGENT_ID] = aid
    is_err, body = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": agent["workbook_id"], "tab": SETUP_TAB,
                                                        "rows": [row], "key": "agent" if aid is None else SETUP_AGENT_ID},
                            timeout=SETUP_ROW_TIMEOUT)
    if is_err:
        raise ApiError(400, body if isinstance(body, dict) else {})
    if aid is not None:
        rows = {k: r for k, r in rows.items() if str(r.get(SETUP_AGENT_ID) or "").strip().lower() != aid}
    rows[row["agent"].strip().casefold()] = row
    try:  # XLI-419: the rows of this account's signed-out computers' agents say "signed out", when and why
        gone = signed_out_setup_rows(rows)
        for by in ("agent", SETUP_AGENT_ID):  # XLI-605: folder agents' rows by their id
            part = [g for g in gone if bool(g.get(SETUP_AGENT_ID)) == (by == SETUP_AGENT_ID)]
            if not part:
                continue
            is_err, _b = mcp_tool(key, "ledger_rows_upsert", {"workbook_id": agent["workbook_id"], "tab": SETUP_TAB,
                                                              "rows": part, "key": by}, timeout=SETUP_ROW_TIMEOUT)
            if not is_err:
                for g in part:
                    rows[g["agent"].strip().casefold()] = g
    except Exception:  # noqa: BLE001  an extra; never the own row's result
        pass
    try:
        write_private(setup_cache_path(agent["workbook_id"]), json.dumps({"at": int(time.time()), "rows": rows}))
    except OSError:
        pass
    log(agent["slug"], "setup row: written")
    return "written"


def setup_row_kick(agent, here):
    """Write the row in the background (the hook goes on at once)."""
    if agent is None or is_person(agent):
        return
    who = [] if isinstance(agent.get("computer"), str) else ["--agent", agent["name"]]  # XLI-576: a folder agent: its folder
    try:
        spawn_detached([sys.executable, os.path.realpath(__file__), *who, "setup-row", "--retry",
                        "--folder", here or ""], here if here and os.path.isdir(here) else HOME)
    except OSError:
        pass


def _agent_here(args):
    folder = None
    if "--folder" in args:
        i = args.index("--folder")
        folder = args[i + 1] if i + 1 < len(args) and args[i + 1] else None
    here = os.path.realpath(folder or session_here())
    return agent_for(here), here


def cmd_setup_row(args):
    """`datastash setup-row`: write this agent's own row in its Setup tab now."""
    agent, here = _agent_here(args)
    if agent is None:
        try:  # XLI-576: this folder's agent on the computer's sign-in (its workbook from one call)
            agent = dds_folder_agent(here)
        except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
            agent = None
    if agent is None:
        print("datastash: no agent here, so there is no Setup row to write.")
        return 1
    tries = SETUP_ROW_TRIES if "--retry" in args else 1
    for n in range(tries):
        try:
            st = write_setup_row(agent, here)
            break
        except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
            # A tab another agent made and has not shared with this one yet is refused: its maker's next write (kicked
            # beside this one) shares it, so a background run tries again a little later.
            code = re.sub(r"[^A-Za-z0-9_]", "", _body_code(e))[:40] if isinstance(e, ApiError) else ""
            log(agent["slug"], f"setup row: not written ({type(e).__name__} {getattr(e, 'status', '')} {code})")
            if n + 1 >= tries:
                print(f"datastash: the Setup row was not written ({type(e).__name__}).")
                return 1
            time.sleep(SETUP_ROW_RETRY_SECONDS)
    print("datastash: the Setup row is written." if st == "written" else "datastash: this agent has no key here.")
    return 0 if st == "written" else 1


def cmd_self_check(args):
    """`datastash self-check`: the full-DDS checklist and what is missing here."""
    agent, here = _agent_here(args)
    print(_plain_typed(checklist_text(agent, here)))
    return 0
