def note_result(inp, rec, body):
    """The person's fixed lines after the note (X2 answers {run_id, kind, targets, removed?, this_agent_last?,
    status_path}): the install list, or what uninstall removed; this agent, when picked, goes last on its own key
    (POST uninstall with the run id), then its local cleanup."""
    lst, targets = rec.get("list") or {"agents": []}, rec.get("targets") or []
    if rec["kind"] in VIS_KINDS:
        return visibility_result(rec, lst, targets, body)
    if not isinstance(body, dict) or body.get("error") or body.get("code"):
        code = body.get("code") if isinstance(body, dict) else None
        return server_refused(body, OTHERS_FAILED_LINE) if rec["kind"] == "install" else (
            BRAKED_LINE if code in ("braked", "rate_limit_exceeded") else server_refused(body))
    if rec["kind"] == "install":
        return install_text(inp, rec, lst)
    names = {a["id"]: a["name"] for a in lst["agents"]}
    own = _signer_of(inp, rec)  # 1.0.13: the agent that signed, when this session has none of its own
    mine = own["agent_id"].lower() if own else None
    here, left = remove_local_targets([t for t in targets if t != mine])  # 1.0.14: this computer's, at once
    others = [names[t] for t in targets if t != mine and t in names and t not in here]
    waiting = _run_waiting(own, body.get("status_path"), others) if own and others else others
    waiting = [n for n in waiting if n not in {show_name(names[t]) for t in here if t in names}]
    done = [show_name(names[t]) for t in targets if t in names]
    kept, why = [], ""
    if own is not None and mine in targets:
        run = body.get("run_id")
        last = uninstall_self(own, run if isinstance(run, str) and re.fullmatch(GRANT_ID_RE, run.lower()) else None)
        if last in (BRAKED_LINE, REFUSED_LINE):
            kept = [show_name(names.get(mine) or own["name"])]
            why = "too many removals just now; wait a few minutes, then try again" if last == BRAKED_LINE \
                else "datastash refused it"
            done = [n for n in done if n not in kept]
    return uninstall_line(done, kept, why, [n for n in waiting if n not in left], left)
