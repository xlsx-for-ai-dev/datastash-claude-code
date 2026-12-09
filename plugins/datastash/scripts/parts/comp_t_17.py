DDS_UNDECIDED = "not decided yet"
DDS_HELP = """usage:
  datastash dds [list]               your own rows in the "DDS implementation" tab: your decision and datastash's status
  datastash dds adopt ITEM           you use this checklist item (e.g. C12)
  datastash dds decline ITEM REASON  you don't, with a one-line reason; a declined item is never asked about again
  datastash dds implement            after the person typed "datastash implement": every item you have not decided yet
  datastash dds summary              then: the person's short lines on what you adopted, declined, and what only they can do
Setup items A1 to A4 are never declined. The status is datastash's own; nobody sets it. Never show this to the person."""


def dds_items():
    """[(id, what, kind, step, who)] of FULL_DDS sections A, B and C (D, the per-role extras, has no rows)."""
    hide = EST_OFF_ITEMS if est_off() else ()  # XLI-497: no C23 while estimates are off
    return [it for head, items in FULL_DDS if head[:1] in DDS_SECTIONS for it in items if it[0] not in hide]


def _dds_reported(kind, agent, here):
    """This computer's own check of one item for the tab: "ok", "missing", "blocked: why" or "not checked"."""
    if kind is None:
        return None
    if kind == "autoupdate":
        try:
            st, why = autoupdate_state()
        except Exception:  # noqa: BLE001
            st, why = None, None
        if st == "blocked":
            return "blocked: " + (_plain_typed(_clean(why, 180)) if why else "auto-update can't be saved on this computer")
    v = _check_item(kind, agent, here)
    return "ok" if v is True else "missing" if v is False else "not checked"


def _dds_newest():
    """The newest datastash this computer knows of: this session's, the installed one, or the one self-update fetched."""
    best = plugin_version()
    for v in (_installed_version(), read_json(SELF_UPDATE_FILE, {}).get("updated_to")):
        if isinstance(v, str) and version_tuple(v) and (version_tuple(best) is None or version_tuple(v) > version_tuple(best)):
            best = v
    return best


def dds_rows(agent, here, only=None):
    """This agent's rows as the plugin sends them (never a status: that is datastash's)."""
    out = []
    for iid, what, kind, step, who in dds_items():
        if only is not None and iid not in only:
            continue
        r = {"item": iid, "what": what}
        rep = _dds_reported(kind, agent, here)
        if rep is not None:
            r["reported"] = rep
            if step:
                r["fix"], r["who"] = step, who
        if iid == "A1":
            r["version"], r["newest"] = plugin_version(), _dds_newest()
        if iid == "C24":  # XLI-444: this computer's own nudge counts, beside datastash's own use count
            r["reported"] = first_counts_line(agent)
        out.append(r)
    return out


def _dds_cache_path(agent):
    return os.path.join(STATE, f"dds-{agent['slug']}.json")


def _ensure_dds_tab(agent, key):
    """The tab, made when this agent reaches none (datastash gives it its fixed columns)."""
    try:
        api_json("POST", "/api/v1/agent/tabs", key, body={
            "workbook_id": agent["workbook_id"], "name": DDS_TAB, "key_column": DDS_TAB_KEY,
            "columns": [{"name": DDS_TAB_KEY, "type": "text"}]}, timeout=DDS_TIMEOUT)
    except ApiError as e:
        if e.status != 409:
            raise


def read_dds_rows(agent, key, timeout=DDS_TIMEOUT):
    """This agent's own rows of the tab: {item: cells}; None when there is no such tab it reaches. Saved for the note."""
    rows = all_tab_rows(key, agent["workbook_id"], DDS_TAB, timeout)
    if rows is None:
        return None
    out, mine = {}, _dds_names(agent)
    for r in rows:
        c = r.get("cells") if isinstance(r, dict) and not r.get("deleted") else None
        if isinstance(c, dict) and mine(str(c.get("agent") or "")) and isinstance(c.get("item"), str):
            out[c["item"]] = c
    try:
        ensure_dirs()
        write_private(_dds_cache_path(agent), json.dumps({"at": int(time.time()), "rows": out}))
    except OSError:
        pass
    return out
