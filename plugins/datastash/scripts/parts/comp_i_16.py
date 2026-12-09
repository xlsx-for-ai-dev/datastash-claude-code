def _installed_version():
    """The datastash version Claude Code has installed for this user (its plugins file), else None."""
    for p in (os.path.join(claude_plugins_dir(), "installed_plugins.json"),):
        d = read_json(p, {})
        plugs = d.get("plugins") if isinstance(d, dict) else None
        if not isinstance(plugs, dict):
            continue
        best = None
        for k, v in plugs.items():
            if not str(k).startswith("datastash@"):
                continue
            for e in (v if isinstance(v, list) else [v]):
                ver = e.get("version") if isinstance(e, dict) else None
                if isinstance(ver, str) and re.fullmatch(r"\d+(\.\d+){1,3}", ver):
                    best = ver if best is None or version_tuple(ver) > version_tuple(best) else best
        if best:
            return best
    return None


def _tmux_name():
    if not os.environ.get("TMUX"):
        return None
    try:
        out = subprocess.run(["tmux", "display-message", "-p", "#S"], capture_output=True, text=True, timeout=3,
                             stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out if re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", out or "") else None


# 1.0.38 (XLI-436, MS's review #14): the habits the "full-DDS missing" column also reports, so it never reads as fully
# adopted while an agent uses none of them. Claims, hand-offs and check-backs come from the usage counter (checkin's
# usage.this_agent: this agent's own calls in the last 7 days; a list is counted apart as "<tool> list", so a read is
# never a use); remember from the Team tab (a fact whose source is this agent). (id, word, tools that count as a use).
HABITS = (("C12", "claims", ("ledger_agent_job",)), ("C13", "hand-offs", ("ledger_agent_handoff",)),
          ("C15", "check-backs", ("ledger_agent_checkback",)), ("C16", "remember", ()))
HABIT_TIMER_SETS = 2  # ledger_timer_set counts as a check-back from this many calls (the plugin sets one 6 AM timer itself)


def _habits_path(agent):
    return os.path.join(STATE, f"habits-{agent['slug']}.json")


def habit_check(agent, key, timeout=SETUP_ROW_TIMEOUT):
    """{"at", "unused": [ids], "unknown": [ids]} for HABITS on this agent's key (network); saved for the Setup row."""
    unknown, unused = [], []
    tools = None
    try:
        err, out = mcp_tool(key, "checkin", {}, timeout=timeout)
        mine = (((out.get("usage") or {}).get("this_agent") or {}).get("last_7_days") or {}) if not err and isinstance(out, dict) else {}
        got = mine.get("tools") if isinstance(mine, dict) else None
        if isinstance(got, list):
            tools = {x["tool"]: x.get("calls") for x in got if isinstance(x, dict) and isinstance(x.get("tool"), str)
                     and _num_ok(x.get("calls"))}
    except Exception:  # noqa: BLE001  not known this time
        tools = None
    facts = None
    try:
        facts = load_facts(agent, key, timeout=timeout)
    except Exception:  # noqa: BLE001
        facts = None
    me = agent["name"].strip().casefold()
    for iid, _word, names in HABITS:
        if iid == "C16":
            if facts is None:
                unknown.append(iid)
            elif not any(isinstance(src, str) and src.strip().casefold() == me for _f, src, _d in facts):
                unused.append(iid)
            continue
        if tools is None:
            unknown.append(iid)
            continue
        used = any((tools.get(n) or 0) > 0 for n in names)
        if iid == "C15":
            used = used or (tools.get("ledger_timer_set") or 0) >= HABIT_TIMER_SETS
        if not used:
            unused.append(iid)
    rec = {"at": int(time.time()), "unused": unused, "unknown": unknown}
    try:
        ensure_dirs()
        write_private(_habits_path(agent), json.dumps(rec))
    except OSError:
        pass
    return rec


def habits_missing(agent, habits=None):
    """The column's habit part: "C12 claims unused", "C16 remember use not known", ... ([] when every habit is used)."""
    h = habits if isinstance(habits, dict) else (read_json(_habits_path(agent), None) if agent else None)
    if not isinstance(h, dict):
        h = {"unused": [], "unknown": [iid for iid, *_r in HABITS]}  # never checked yet: not known, never "none"
    out = []
    for iid, word, _n in HABITS:
        if iid in (h.get("unused") or []):
            out.append(f"{iid} {word} unused")
        elif iid in (h.get("unknown") or []):
            out.append(f"{iid} {word} use not known")
    return out


def setup_row_cells(agent, here, checks=None, habits=None):
    """This agent's own row as the plugin knows it (no secret, no id). Identity first, then setup."""
    checks = self_check(agent, here) if checks is None else checks
    name = agent["name"] if agent else ""
    others = []
    folder = _folder_name(here) if here and linkable(here) else None
    if folder and folder.casefold() != name.casefold():
        others.append(f"{folder} (folder)")
    t = _tmux_name()
    if t and t.casefold() != name.casefold():
        others.append(f"{t} (tmux)")
    try:
        host = socket.gethostname().split(".")[0]
    except OSError:
        host = "this computer"
    running = plugin_version()
    installed = _installed_version() or running
    reg = agent is not None and _check_item("registered", agent, here) is True  # XLI-576: a folder agent counts
    signed = _check_item("signed_in", agent, here)
    sync = sync_on()
    miss = missing_items(checks)
    first = next((c for c in miss if c[4] == "the person"), miss[0] if miss else None)
    return {
        "agent": name,
        "other names": ", ".join(others),
        "line": "",
        "does": "",
        "computer / OS user": f"{host} / {_user()}",
        "reach": "datastash inbox",
        "plugin (installed / running)": f"{installed} / {running}",
        "registered": "yes" if reg else ("no: this computer is not signed in" if signed is False else "no"),
        "typed sync": ("yes" if sync else "no") + ("; computer signed in" if signed else
                                                   "; computer not signed in" if signed is False else ""),
        "full-DDS missing": ", ".join([f"{iid} {_short(what)}" for iid, what, *_r in miss]
                                      + habits_missing(agent, habits)) or "none",  # 1.0.38: the habits too
        "next step": _plain_typed(first[3]) if first else "none",
        "who does it": first[4] if first else "",
        "last checked": _utc_minute(),
    }


def _short(what):
    w = re.sub(r"\*\*([^*]+)\*\*", r"\1", what).rstrip(".")
    return w if len(w) <= 40 else w[:38].rstrip() + "..."


def merge_setup_row(old, new):
    """The row to write: the plugin's setup fields always; identity fields only where the row has none (the person's own
    words stay); the row's own key spelling kept."""
    out = {k: new.get(k, "") for k in SETUP_COLUMNS}
    old = old if isinstance(old, dict) else {}
    if isinstance(old.get("agent"), str) and old["agent"].strip():
        out["agent"] = old["agent"]
    for k in SETUP_IDENTITY:
        v = old.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v
    return out


def setup_cache_path(workbook_id):
    return os.path.join(STATE, f"setup-{_wb_tag(workbook_id)}.json")


_TAB_PAGES = None


def _tab_pages():
    """XLI-692: the paging helper beside this script (scripts/tab_pages.py), loaded once by its path."""
    global _TAB_PAGES
    if _TAB_PAGES is None:
        import importlib.machinery
        import importlib.util
        src = os.path.join(os.path.dirname(os.path.realpath(__file__)), "tab_pages.py")
        loader = importlib.machinery.SourceFileLoader("datastash_tab_pages", src)
        spec = importlib.util.spec_from_file_location("datastash_tab_pages", src, loader=loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        _TAB_PAGES = mod
    return _TAB_PAGES


def all_tab_rows(key, workbook_id, tab, timeout, deadline=None):
    """XLI-692: every row of the tab, paged until datastash says there are no more (no row or page limit). None when
    there is no such tab this caller reaches (403/404 on the first page). A page that fails part-way raises, as does a
    repeated cursor (tab_pages.PagingBroken, a ValueError) or a deadline passed mid-read (TimeoutError): never part of
    the tab handed back as the whole of it."""
    first = [True]

    def page(cursor):
        wait = timeout
        if deadline is not None:
            wait = deadline - time.time()
            if wait <= 0.2:
                raise TimeoutError(f"reading the {tab} tab took too long")
        q = {"workbook_id": workbook_id, "tab": tab, "limit": 200}
        if cursor:
            q["after"] = cursor
        try:
            return api_json("GET", ROWS_PATH + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote), key,
                            timeout=wait)
        except ApiError as e:
            if first[0] and e.status in (403, 404):
                raise _NoTab() from None
            raise
        finally:
            first[0] = False

    try:
        return _tab_pages().all_rows(page)
    except _NoTab:
        return None


class _NoTab(Exception):
    pass


def read_setup_rows(key, workbook_id, timeout=SETUP_ROW_TIMEOUT):
    """{agent name casefolded: cells} of the Setup tab (None when there is no such tab this agent reaches)."""
    rows = all_tab_rows(key, workbook_id, SETUP_TAB, timeout)
    if rows is None:
        return None
    out = {}
    for r in rows:
        c = r.get("cells") if isinstance(r, dict) and not r.get("deleted") else None
        if isinstance(c, dict) and isinstance(c.get("agent"), str) and c["agent"].strip():
            out[c["agent"].strip().casefold()] = {k: c.get(k) for k in SETUP_COLUMNS}
            if isinstance(c.get(SETUP_AGENT_ID), str) and c[SETUP_AGENT_ID].strip():  # XLI-605: a folder agent's row
                out[c["agent"].strip().casefold()][SETUP_AGENT_ID] = c[SETUP_AGENT_ID].strip()
    try:
        ensure_dirs()
        write_private(setup_cache_path(workbook_id), json.dumps({"at": int(time.time()), "rows": out}))
    except OSError:
        pass
    return out


def read_setup_cache(workbook_id):
    c = read_json(setup_cache_path(workbook_id), {})
    if not _num_ok(c.get("at")) or time.time() - c["at"] > SETUP_CACHE_MAX or not isinstance(c.get("rows"), dict):
        return None
    return c["rows"]


def _ensure_setup_tab(agent, key):
    """The Setup tab with the hand-made tab's columns (key "agent"): made when this agent reaches none."""
    try:
        api_json("POST", "/api/v1/agent/tabs", key, body={
            "workbook_id": agent["workbook_id"], "name": SETUP_TAB, "key_column": "agent",
            "columns": [{"name": c, "type": "text"} for c in SETUP_COLUMNS]}, timeout=SETUP_ROW_TIMEOUT)
    except ApiError as e:
        if e.status != 409:
            raise
