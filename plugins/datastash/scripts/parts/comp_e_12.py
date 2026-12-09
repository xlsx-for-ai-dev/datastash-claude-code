def _est_card_arg(a):
    if TRK_GH_RE.fullmatch(a):
        return a
    m = re.fullmatch(r"#?([A-Za-z][A-Za-z0-9]{1,9})-(\d{1,7})", a)
    return f"{m.group(1).upper()}-{int(m.group(2))}" if m else None


def est_total_line(rows, figs, now, done=None):
    """XLI-451: a list's total: the cards with a figure, the time left (each card's figure less its time so far) for the
    done-around time, and how many have not enough data yet. XLI-455: a done card (its actual, or marked done) is not
    part of what is left: never in the total or the done-around time, only counted as done."""
    done = done or {}
    total = left = 0.0
    thin = finished = 0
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
    n = len(rows)
    dn = f"{finished} done" if finished else ""
    if finished == n:
        return f"All {n} cards: done"
    if thin + finished == n:
        return f"All {n} cards: not enough data yet" + (f" ({dn})" if dn else "")
    some = "; ".join(x for x in (dn, f"{thin} not enough data yet" if thin else "") if x)
    some = f" ({some})" if some else ""
    return f"All {n} cards: about {est_hours(total)} left{some}; done around {est_when(now + left * 60)}"
