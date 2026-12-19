# XLI-1167 / XLI-1168 (XLI-1172 cut 2, behind dogfood_on("process-steps")): the one hardened list and the one trip writer.
# A ledger rule is linked to a Process rules row by its name "<rule_id>: <words>". The workbook's own rules decide what flags
# (the step row's save answers `flagged`); the only coded list is scripts/process-rules.json {"hardened": [ids]}, which
# ships EMPTY and is changed only by a reviewed release. A flag whose rule name starts with a hardened id + ":" blocks (the
# helper start, or the merge, deploy and close command). Every linked flag writes one row to "Rule trips" of the agent's own
# workbook: only trip (call id + rule id), rule_id, step_id, card, time and the verdict (flag or block) leave the computer.
# Fails open: a missing or broken file, a refused or unreachable trip tab, or any error lets the call go on (a broken file
# is told to the AI once a session).
PROCESS_RULES_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "process-rules.json")
RULE_NAME_RE = re.compile(r"([A-Za-z][A-Za-z0-9]*-\d+):")
RULE_TRIPS_TAB = "Rule trips"
RULES_FILE_NOTE = ("datastash: the process rules file could not be read here, so no rule blocked this call; it went on.")
RULE_BLOCK_LINE = "datastash: {rule}: {reason}. {what} A flag you think is wrong goes to EPM."


def hardened_ids():
    """The set of hardened rule ids from the shipped file. Raises on a missing or bad file (the caller fails open)."""
    with open(PROCESS_RULES_PATH, encoding="utf-8") as f:
        got = json.load(f)
    ids = got.get("hardened") if isinstance(got, dict) else None
    if not isinstance(ids, list) or not all(isinstance(x, str) and re.fullmatch(RULE_NAME_RE.pattern[:-1], x) for x in ids):
        raise ValueError("bad process rules file")
    return frozenset(ids)


def rules_judge(inp, agent, key, tid, card, step_id, flagged, what):
    """(deny line or None, note or None, blocking rule id or None) for the flags of one step row's own save. Writes one trip row per linked flag
    (one call, only on a trip). `what` is the sentence that says what was stopped. Never raises."""
    try:
        linked = {}
        for fl in flagged if isinstance(flagged, list) else []:
            m = RULE_NAME_RE.match(fl.get("rule") or "") if isinstance(fl, dict) and isinstance(fl.get("rule"), str) else None
            if m and m.group(1) not in linked:
                linked[m.group(1)] = fl
        if not linked:
            return None, None, None
        note, hard = None, frozenset()
        try:
            hard = hardened_ids()
        except Exception:  # noqa: BLE001  can't tell which rules are hardened: nothing blocks
            note = _told_once(inp, "rules-file-told", RULES_FILE_NOTE)
        stop = next((r for r in linked if r in hard), None)
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        rows = [{"trip": f"{tid}:{r}", "rule_id": r, "step_id": step_id, "card": card, "at": now,
                 "outcome": "block" if r == stop else "flag"} for r in linked]
        try:
            api_json("POST", ROWS_PATH, key, timeout=HELD_TIMEOUT,
                     body={"workbook_id": agent["workbook_id"], "tab": RULE_TRIPS_TAB, "key": "trip", "rows": rows})
        except Exception:  # noqa: BLE001  a trip that can't be written never changes the answer
            pass
        if stop is None:
            return None, note, None
        fl = linked[stop]
        why = _clean(str(fl.get("reason") or "").replace(" Saved anyway.", ""), 400)
        return RULE_BLOCK_LINE.format(rule=_clean(fl["rule"], 120), reason=why, what=what), note, stop
    except Exception:  # noqa: BLE001
        return None, None, None
