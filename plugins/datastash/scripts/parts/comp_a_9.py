_WB_ID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def note_workbook_move(c, new):
    """Before an agent's config takes workbook `new`: keep the one it leaves in c["moved_from"] (a move back drops it)."""
    old, now = c.get("workbook_id"), int(time.time())
    kept = [m for m in (c.get("moved_from") or []) if isinstance(m, dict) and isinstance(m.get("workbook_id"), str)
            and _WB_ID_RE.fullmatch(m["workbook_id"]) and _num_ok(m.get("at")) and now - m["at"] < MOVED_KEEP
            and m["workbook_id"].lower() not in (str(new).lower(), str(old).lower())]
    if isinstance(old, str) and _WB_ID_RE.fullmatch(old) and isinstance(new, str) and old.lower() != new.lower():
        kept.append({"workbook_id": old, "at": now})
    if kept:
        c["moved_from"] = kept[-MOVED_MAX:]
    else:
        c.pop("moved_from", None)


def moved_workbooks(agent):
    """The workbooks this agent moved from, still looked at (newest last)."""
    c = read_json(conf_path(agent["slug"]), {})
    now, cur = time.time(), str(agent.get("workbook_id") or "").lower()
    return [m["workbook_id"] for m in (c.get("moved_from") or []) if isinstance(m, dict)
            and isinstance(m.get("workbook_id"), str) and _WB_ID_RE.fullmatch(m["workbook_id"])
            and _num_ok(m.get("at")) and now - m["at"] < MOVED_KEEP and m["workbook_id"].lower() != cur]


def _forget_moved(agent, wid):
    """Drop one earlier workbook from the agent's config, under its config lock (never races a link or register)."""
    with ConfLock(agent["slug"]):
        c = read_json(conf_path(agent["slug"]), None)
        if isinstance(c, dict) and isinstance(c.get("moved_from"), list):
            c["moved_from"] = [m for m in c["moved_from"] if not (isinstance(m, dict) and m.get("workbook_id") == wid)]
            if not c["moved_from"]:
                c.pop("moved_from")
            write_private(conf_path(agent["slug"]), json.dumps(c, indent=2))
