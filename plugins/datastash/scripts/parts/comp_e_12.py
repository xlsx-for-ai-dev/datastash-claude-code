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
