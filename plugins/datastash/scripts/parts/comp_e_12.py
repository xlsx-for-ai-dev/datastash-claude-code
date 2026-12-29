def _est_card_arg(a):
    if TRK_GH_RE.fullmatch(a):
        return a
    m = re.fullmatch(r"#?([A-Za-z][A-Za-z0-9]{1,9})-(\d{1,7})", a)
    return f"{m.group(1).upper()}-{int(m.group(2))}" if m else None


def est_total_line(rows, figs, now, done=None, lanes=None, tail=None):
    """XLI-451: a list's total: the cards with a figure, the time left (each card's figure less its time so far) for the
    done-around time, and how many have not enough data yet. XLI-455: a done card (its actual, or marked done) is not
    part of what is left: never in the total or the done-around time, only counted as done. XLI-1433: with lanes, what
    is left is the longest lane (each card's left less the landing tail, scheduled longest first) plus one landing for
    the list; the plain sum of what is left shows as "of card work". lanes None: the old line, byte for byte."""
    done = done or {}
    total = left = 0.0
    thin = finished = 0
    lefts = []
    for c, m, _n, actual in rows:
        if actual or c in done:
            finished += 1
            continue
        f = figs.get(c) or {}
        if f.get("minutes") is None:
            thin += 1
            continue
        total += f["minutes"]
        left += max(0.0, f["minutes"] - (f.get("so_far") or 0.0))
        lefts.append(max(0.0, f["minutes"] - (f.get("so_far") or 0.0)))
    n = len(rows)
    dn = f"{finished} done" if finished else ""
    if finished == n:
        return f"All {n} cards: done"
    if thin + finished == n:
        return f"All {n} cards: not enough data yet" + (f" ({dn})" if dn else "")
    some = "; ".join(x for x in (dn, f"{thin} not enough data yet" if thin else "") if x)
    if lanes is not None:
        t = max(0.0, float(tail or 0))
        left = est_lanes_schedule([max(0.0, x - t) for x in lefts], lanes) + (t if lefts else 0.0)
        some = "; ".join(x for x in (f"{est_hours(sum(lefts))} of card work", some) if x)
        word = "lane" if lanes == 1 else "lanes"
        batch = ", landing as one batch" if t > 0 else ""
        return (f"All {n} cards: about {est_hours(left)} left in {lanes} {word}{batch} ({some}); "
                f"done around {est_when(now + left * 60)}")
    some = f" ({some})" if some else ""
    return f"All {n} cards: about {est_hours(total)} left{some}; done around {est_when(now + left * 60)}"


def est_lanes_schedule(times, lanes):
    """XLI-1433: the longest lane when the times run in that many lanes, longest first, each to the least-loaded lane
    (Graham's LPT rule); a card is never split across lanes."""
    loads = [0.0] * max(1, int(lanes or 1))
    for t in sorted(times, reverse=True):
        loads[loads.index(min(loads))] += t
    return max(loads) if times else 0


def est_lanes(agent, here, now):
    """XLI-1433: the lanes running now: the distinct cards of this agent's live subagent jobs on this computer (any
    live session of it) and the `on` cards of its saved status `running` for this project. At least 1."""
    s, cards = agent["slug"], set()
    paths, me, (mypid, mystart) = _jobs_paths(s), _device_name(), _jobs_proc()
    for rec in _jobs_read(s)["jobs"].values():
        if isinstance(rec, dict) and rec.get("kind") == "subagent" and not _jobs_num(rec.get("ended")) \
                and _est_card_arg(str(rec.get("card") or "")) \
                and _jobs_alive(rec, me, mypid, mystart, paths, now) in ("running", "other"):
            cards.add(_est_card_arg(rec["card"]))
    try:
        key = (agent["name"].lower(), _project_name(linked_folder(agent, here)).lower())
        for r in (read_status_cache(agent["workbook_id"]) or {}).get("agents") or []:
            if isinstance(r, dict) and _row_key(r) == key:
                cards |= {_est_card_arg(x.get("on") or "") for x in r.get("running") or [] if isinstance(x, dict)}
    except (KeyError, TypeError, AttributeError, OSError):
        pass
    return max(1, len(cards - {None}))


def est_tail(client, agent_name, spans, now, since):
    """XLI-1433: the list's one landing, in session minutes: per finished card of this agent, the session minutes of
    its look-back stretches inside its first build-green pass to first live-after pass window (a stretch partly inside
    counts pro rata); the recency-weighted median of those (as est_figure weighs). Fewer than EST_MIN_CARDS windows,
    no client (--local) or any read problem: 0."""
    if client is None:
        return 0
    try:
        rows = client.filter(STEPCMD_TAB, {"and": [{"eq": ["agent", agent_name]}, {"eq": ["result", "pass"]}]})
    except CiProblem:
        return 0
    first = {}
    for r in rows:
        at, step = ci_instant(r.get("at")), r.get("step")
        if r.get("agent") != agent_name or r.get("result") != "pass" or step not in ("build-green", "live-after") \
                or at is None:
            continue
        for c in {x.strip() for x in str(r.get("cards") or "").split(",") if x.strip()}:
            old = first.setdefault(c, {}).get(step)
            first[c][step] = at if old is None else min(old, at)
    vals = []
    for c, w in first.items():
        a, b = w.get("build-green"), w.get("live-after")
        if a is None or b is None or b < a:
            continue
        mins = 0.0
        for x in spans.get(c) or []:
            m, x0 = float(x[0] or 0), x[1]
            x1 = x[2] if isinstance(x[2], (int, float)) else x0
            over = max(0.0, min(x1, b) - max(x0, a))
            mins += m * over / (x1 - x0) if x1 > x0 else (m if a <= x0 <= b else 0.0)
        wt = 0.5 ** (max(0.0, now - b) / 86400.0 / EST_HALF_LIFE_DAYS)
        vals.append((mins, wt * (EST_RECALC_OLD_WEIGHT if isinstance(since, (int, float)) and b < since else 1.0)))
    if len(vals) < EST_MIN_CARDS:
        return 0
    return _est_quantile(sorted(vals), 0.5)


def _est_int(v):
    """A whole count of lines, or None (a bool, a word or a negative is no count)."""
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def est_sizes(client, agent_name):
    """XLI-1433 Part C: {card: {"lines", "actual"}} from this agent's own pass facts: the plan fact's planned_lines (the
    latest), until a merge fact lists the card in `lines`; then the added + deleted of its own member PRs. A card with
    neither is not in the result. No client (--local) or any read problem: {}."""
    if client is None:
        return {}
    try:
        rows = client.filter(STEPCMD_TAB, {"and": [{"eq": ["agent", agent_name]}, {"eq": ["result", "pass"]}]})
    except CiProblem:
        return {}
    planned, merged = {}, {}
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("agent") != agent_name or r.get("result") != "pass":
            continue
        at = ci_instant(r.get("at")) or 0
        if r.get("step") == "plan" and _est_int(r.get("planned_lines")) is not None:
            for c in {x.strip() for x in str(r.get("cards") or "").split(",") if x.strip()}:
                if at >= planned.get(c, (-1, 0))[0]:
                    planned[c] = (at, _est_int(r["planned_lines"]))
        elif r.get("step") == "merge":
            lines = r.get("lines")
            if isinstance(lines, str):
                try:
                    lines = json.loads(lines)
                except ValueError:
                    lines = None
            for x in lines if isinstance(lines, list) else []:
                a, d = (_est_int(x.get("added")), _est_int(x.get("deleted"))) if isinstance(x, dict) else (None, None)
                if a is not None and d is not None and _est_card_arg(str(x.get("card") or "")):
                    merged.setdefault(_est_card_arg(x["card"]), {})[str(x.get("pr"))] = a + d  # one per member PR
    out = {c: {"lines": n, "actual": False} for c, (_t, n) in planned.items()}
    out.update({c: {"lines": sum(prs.values()), "actual": True} for c, prs in merged.items()})
    return out


def est_size_bands(sizes):
    """XLI-1433 Part C: the quartile cuts (q1, q2, q3) of the actual sizes only (Hyndman and Fan's type 4: the
    empirical distribution, interpolated); None when no card has one."""
    xs = sorted(v["lines"] for v in (sizes or {}).values() if isinstance(v, dict) and v.get("actual"))
    if not xs:
        return None

    def q(p):
        h = len(xs) * p
        lo = int(h)
        return xs[0] if lo < 1 else xs[-1] if lo >= len(xs) else xs[lo - 1] + (h - lo) * (xs[lo] - xs[lo - 1])
    return (q(0.25), q(0.5), q(0.75))


def est_size_band(lines, bands):
    """XLI-1433 Part C: "S" up to q1, "M" up to q2, "L" up to q3, "XL" above (a size at a cut is in the lower band)."""
    for name, cut in zip(("S", "M", "L"), bands):
        if lines <= cut:
            return name
    return "XL"


def est_report(client, tab, agent, weeks, now, problem=None):
    """XLI-1433 Part B: `datastash estimate report [--weeks N]`: per ISO week (the person's zone), the cards marked
    done with an estimate and an actual: count, sums and median error ((actual - estimate) / estimate); before vs now;
    the cards Process Tracking closed with no `estimate done`; bulk marks (several cards on one done_at second), named
    and left out of the figures. Never fails: no data or a read problem prints a plain line, exit 0. cmd_estimate
    gives it the account door it opened (client None: no key)."""
    import statistics
    head = "Estimate report:"
    try:
        if problem is not None:
            raise problem
        rows = client.filter(tab, {"ne": ["card", ""]}) if client is not None and tab else []
        closes = client.filter(STEPCMD_TAB, {"and": [{"eq": ["agent", agent["name"]]}, {"eq": ["step", "close"]},
                                                     {"eq": ["result", "pass"]}]}) if client is not None else []
    except CiProblem as e:
        print(f"{head} could not read datastash ({e}); try again later.")
        return 0

    def week(t):
        y, w, _d = _est_local(t)[0].isocalendar()
        return f"{y}-W{w:02d}"
    cut = est_day_start(now, _est_local(now)[0].isoweekday() - 1 + 7 * (weeks - 1)) if weeks else None
    marks, done = {}, set(est_done_cards())
    for r in rows:
        t = ci_instant(r.get("done_at"))
        if isinstance(r.get("card"), str) and t is not None:
            done.add(r["card"])
            if cut is None or t >= cut:
                marks.setdefault(int(t), []).append(r)
    bulk, per = [], {}
    for t, rs in sorted(marks.items()):
        if len(rs) > 1:
            bulk.append(f"{week(t)} " + ", ".join(sorted(r["card"] for r in rs)))
            continue
        e, a = _est_num(rs[0].get("estimate_minutes")), _est_num(rs[0].get("actual_minutes"))
        if e and a is not None:
            per.setdefault(week(t), []).append((e, a, (a - e) / e * 100.0))
    closed = {}
    for r in closes:
        t = ci_instant(r.get("at"))
        if r.get("agent") == agent["name"] and r.get("step") == "close" and r.get("result") == "pass" and \
                t is not None and (cut is None or t >= cut):
            for c in {x.strip() for x in str(r.get("cards") or "").split(",") if x.strip()} - done:
                closed.setdefault(c, t)
    med = lambda xs: statistics.median(x[2] for x in xs)  # noqa: E731
    pc = lambda v: f"{v:+.0f}%"  # noqa: E731
    out = [head] if per else [f"{head} not enough data yet (no single card marked done with an estimate"
                              f"{' in these weeks' if weeks else ''})"]
    for w in sorted(per):
        xs = per[w]
        out.append(f"  {w}: {len(xs)} card{'s' if len(xs) != 1 else ''}, estimated {est_hours(sum(x[0] for x in xs))}, "
                   f"actual {est_hours(sum(x[1] for x in xs))}, median error {pc(med(xs))}")
    if per:
        last = max(per)
        old = [x for w in per if w != last for x in per[w]]
        out.append("  Median error: " + (f"before {pc(med(old))} ({len(old)} cards), " if old else "") +
                   f"now {pc(med(per[last]))} ({len(per[last])} cards, {last})")
    if closed:
        out.append("  Closed by Process Tracking with no `estimate done`: " +
                   ", ".join(sorted(closed, key=lambda c: (closed[c], c))))
    if bulk:
        out.append("  Bulk marks (one done time for several cards; left out of the figures): " + "; ".join(bulk))
    print("\n".join(out))
    return 0


def est_who(inp=None, look=True):
    """XLS-13334 d1: (agent, key, folder) for `datastash estimate` and time per card. A keyed agent: its own record, key
    None (its caller reads its key, as before; XLI-963 6a: no new sender site). Else, on the computer's sign-in, this session's folder agent (the session's pinned folder, never the
    cwd): its label as name, its id from the cached folder identity, its workbook by one lookup, and the sign-in call as
    key. look False: no lookup (no workbook, no key). No sign-in, no agent here or no workbook: (None, None, cwd)."""
    agent = _own_agent(inp or {})
    if agent is not None:
        return agent, None, os.getcwd()
    try:
        idn = identity(inp=inp, lookup=True)
    except NoStartFolder:
        idn = None
    fa = folder_agent_here(idn.folder, this_session(inp)) if idn is not None and idn.mode == "folder" else None
    if fa is None:
        return None, None, os.getcwd()
    ident = read_json(_folder_identity_path(fa["slug"]), {})
    aid = ident.get("agent_id") if isinstance(ident, dict) and isinstance(ident.get("agent_id"), str) else None
    agent = dict(fa, name=agent_label(fa), agent_id=aid)
    if not look:
        return agent, None, idn.folder
    try:
        agent["workbook_id"] = computer_workbook(idn.call)
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError):
        agent["workbook_id"] = None
    return (agent, idn.call, idn.folder) if agent["workbook_id"] else (None, None, os.getcwd())


def est_past_error(client, tab):
    """XLS-13334 d5: the median error factor (the larger of actual / estimate and estimate / actual) over this agent's
    done Estimates rows with an estimate and an actual, bulk marks (several cards on one done_at second) left out as
    the report leaves them; None under EST_MIN_CARDS rows, with no client or tab, or on a read problem."""
    import statistics
    if client is None or not tab:
        return None
    try:
        rows = client.filter(tab, {"ne": ["card", ""]})
    except CiProblem:
        return None
    marks = {}
    for r in rows if isinstance(rows, list) else []:
        t = ci_instant(r.get("done_at")) if isinstance(r, dict) and isinstance(r.get("card"), str) else None
        if t is not None:
            marks.setdefault(int(t), []).append(r)
    xs = []
    for rs in marks.values():
        e, a = (_est_num(rs[0].get("estimate_minutes")), _est_num(rs[0].get("actual_minutes"))) if len(rs) == 1 \
            else (None, None)
        if e and a:
            xs.append(max(a / e, e / a))
    return statistics.median(xs) if len(xs) >= EST_MIN_CARDS else None
