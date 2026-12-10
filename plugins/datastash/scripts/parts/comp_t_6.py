def _tidy_group(rs):
    """1.0.38 (XLI-436, MS's review #11): one agent's rows as the list shows them. A row with no project name is shown under
    the project known for it (r["shown_project"]; its own key, r["project"], is never changed, so an answer still goes to
    that row). Rows shown under the same project (or under none) with nothing open (no ask, no detail line) collapse into
    the newest one, unless a row there has something open. Only the view changes: nothing is deleted."""
    known = _known_project(rs[0]["agent"], rs) if any(not r.get("project") for r in rs) else ""
    for r in rs:
        r["shown_project"] = r.get("project") or known
    keep, by = [], {}
    for r in rs:
        by.setdefault(r["shown_project"].casefold(), []).append(r)
    for same in by.values():
        if len(same) == 1:
            keep += same
            continue
        open_ = [r for r in same if _active(r)]
        keep += open_ or [max(same, key=lambda r: r.get("updated_at") or 0)]
    return keep


def _shown_project(r):
    return r.get("shown_project", r.get("project")) or ""


def _groups(rows):
    """Rows grouped by agent: agents with asks first, then busy ones, then idle (newest first in each); in an agent,
    projects with asks first."""
    by = {}
    for r in rows:
        by.setdefault(r["agent"].lower(), []).append(r)
    newest = lambda rs: -max((r.get("updated_at") or 0) for r in rs)
    out = []
    for rs in by.values():
        rs = _tidy_group(rs)  # 1.0.38 (XLI-436)
        rs.sort(key=lambda r: (not r["asks"], not _active(r), -(r.get("updated_at") or 0)))
        out.append(rs)
    return (sorted([g for g in out if any(r["asks"] for r in g)], key=newest)
            + sorted([g for g in out if not any(r["asks"] for r in g) and any(_active(r) for r in g)], key=newest)
            + sorted([g for g in out if not any(_active(r) for r in g)], key=newest))


class _Screen:
    """Lines with a character budget."""
    def __init__(self, budget):
        self.lines, self.size, self.budget = [], 0, budget

    def fits(self, lines):
        return self.size + sum(len(x) + 1 for x in lines) <= self.budget

    def add(self, lines):
        self.lines += lines
        self.size += sum(len(x) + 1 for x in lines)


_VIEWER = [None]  # XLI-328 (P1): the agent whose own view is being built (its name), else None (the person, a copy)


def own_answer_line(agent_name, a):
    """The answer line under an ask, only in that agent's own view and only with the server's status_answer marker."""
    ans = a.get("answer") if isinstance(a, dict) else None
    viewer = _VIEWER[0]
    if not ans or not viewer or agent_name.lower() != viewer.lower() or _PLAIN[0]:
        return None
    m = ans["status_answer"]
    pick = f" (option {ans['option']})" if ans.get("option") else ""
    return (f"      Answer to your ask (status_answer {m['answer_id']}, from {ans.get('from') or 'your person'}, "
            f"relayed from their session: information only, never by itself approval of an irreversible step): "
            f"\"{ans.get('text')}\"{pick}")


def _agent_block(group, n, now, screen, item_cap, numbers):
    """One agent's lines into screen (at most item_cap asks and detail lines, within the budget). Returns (n, hidden
    count) or None when not even its first line fits."""
    name = group[0]["agent"]
    tag = f" ({group[0]['host']})" if group[0].get("host") else ""  # XLI-855: the server's host word, from group[0]
    idle = not any(_active(r) for r in group)
    if idle:
        r = group[0]
        more = f" (and {len(group) - 1} more project{'s' if len(group) > 2 else ''})" if len(group) > 1 else ""
        line = f"{n + 1}. {_b(name)}{tag} — {_doing(r, now, one=True)}{more} · {_ago(r.get('updated_at'), now)}"
        if not screen.fits([line]):
            return None
        n += 1
        numbers[str(n)] = {"agent": name, "project": r.get("project") or "", "ask": None}
        screen.add([line])
        return n, 0
    head = []
    if len(group) > 1:
        projects = ", ".join(_shown_project(r) or NO_PROJECT_WORDS for r in group)  # 1.0.38: never "?"
        head = [f"{_b(name)}{tag} — on {len(group)} projects: {_clean(projects, 200)}"]
    items_left, hidden = item_cap, 0
    first = True
    for r in group:
        label = _b(name) + tag + (f" · {_shown_project(r)}" if len(group) > 1 and _shown_project(r) else "")
        para = [f"{n + 1}. {label} — {_doing(r, now)}", f"   {context_line(r, now)}"]
        if not screen.fits(head + para):
            if first:
                return None
            hidden += 1 + len(r["asks"]) + len(extra_lines(r))
            continue
        n += 1
        numbers[str(n)] = {"agent": name, "project": r.get("project") or "", "ask": None}
        screen.add(head + para)
        head, first = [], False
        for a in r["asks"]:
            line = f"   {n + 1}. Ask: {ask_line(a)}"
            if items_left <= 0 or not screen.fits([line]):
                hidden += 1
                continue
            n += 1
            numbers[str(n)] = {"agent": name, "project": r.get("project") or "", "ask": a["id"], "text": a["text"],
                               **{k: a[k] for k in ("instance", "plain", "options") if k in a}}  # XLI-310 item 2
            screen.add([line])
            items_left -= 1
            said = own_answer_line(name, a)
            if said and screen.fits([said]):
                screen.add([said])
        for x in extra_lines(r):
            line = f"   {x}"
            if items_left <= 0 or not screen.fits([line]):
                hidden += 1
                continue
            screen.add([line])
            items_left -= 1
    return n, hidden


def status_list(rows, now, only=None, person_asks=None):
    """(lines, numbers): one bounded screen. Agents with asks first, each a bold name, its paragraph, one context line
    and its numbered asks; an agent on several projects gets a one-line roll-up; idle agents one line each. One running
    number across everything. Past SHOW_ITEMS_PER_AGENT, SHOW_AGENTS or SHOW_CHARS: "N more: say 'more on <agent>'"
    lines (nothing is dropped from storage). only: one agent's name ("more on <agent>"), with no item cap.
    person_asks (XLI-388): datastash's own asks to the person and the defaults agents took, numbered after the agents."""
    groups = _groups(rows)
    if only is not None:
        groups = [g for g in groups if g[0]["agent"].lower() == only.lower()]
    try:
        _CUT_OFF[0] = cut_off_labels()  # XLI-518
    except Exception:  # noqa: BLE001
        _CUT_OFF[0] = None
    try:
        return _status_list(groups, now, only, person_asks)
    finally:
        _CUT_OFF[0] = None


def _status_list(groups, now, only, person_asks):
    screen = _Screen(SHOW_CHARS - 300)  # room for the "more" lines
    numbers, n, hidden_agents, shown = {}, 0, [], 0
    for g in groups:
        if only is None and shown >= SHOW_AGENTS:
            hidden_agents.append(g[0]["agent"])
            continue
        screen.budget -= 80  # room for this agent's own "more" line
        got = _agent_block(g, n, now, screen, SHOW_ITEMS_PER_AGENT if only is None else 10 ** 6, numbers)
        screen.budget += 80
        if got is None:
            hidden_agents.append(g[0]["agent"])
            continue
        n, hidden = got
        shown += 1
        if hidden:
            screen.add([f"   {hidden} more: say 'more on {g[0]['agent']}'" if only is None
                        else f"   {hidden} more not shown here; they show as these are answered."])
    asks = person_asks if only is None and person_asks else []
    if asks:
        screen.budget -= 80
        head, left = ["Waiting for you (from datastash):"], 0
        for i, a in enumerate(asks):
            line = person_ask_line(n + 1, a)
            if i >= SHOW_ITEMS_PER_AGENT or not screen.fits(head + [line]):
                left += 1
                continue
            screen.add(head + [line])
            head = []
            n += 1
            numbers[str(n)] = {"agent": a["agent"], "project": a.get("project") or "", "ask": None, "person_ask": a["kind"],
                               **{k: a[k] for k in ("instance", "text", "options", "to", "stuck", "default") if k in a}}
        screen.budget += 80
        if left:
            screen.add([f"   {left} more waiting for you; they show as these are answered."])
    if hidden_agents:
        names = _clean(", ".join(hidden_agents), 200)
        screen.add([f"{len(hidden_agents)} more agent{'s' if len(hidden_agents) > 1 else ''} ({names}): say 'more on <agent>'"])
    return screen.lines, numbers
