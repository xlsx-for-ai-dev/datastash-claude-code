# XLI-1081 (XLI-909 S1): the plain-code burn detector; nothing calls it yet (S3 wires it). Plan Q2, R2, R8-R10.
BURN_HISTORY_HOURS = 48     # history: the 48 h before the judged hour
BURN_HISTORY_MIN = 6        # non-zero history hours needed for a spike baseline (their median)
BURN_SPIKE_TIMES = 4        # spike: usd >= max(4 x median, 10 USD)
BURN_SPIKE_MIN_USD = 10
BURN_CEILING_USD = 25       # fewer history hours: usd >= 25 USD
BURN_IDLE_HOURS = 3         # idle: 3 hours in a row, each >= 0.50 USD and woken False
BURN_IDLE_USD = 0.5
BURN_QUIET_HOURS = 6        # one notice per agent and rule per 6 h, counted from the sent hour inclusive


def _burn_hour(v):
    """An ISO hour (or datetime) as a UTC datetime on the hour; None when it is not one."""
    from datetime import datetime, timezone
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(v.replace("Z", "+00:00"))
        d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
        return d.replace(minute=0, second=0, microsecond=0)
    except Exception:
        return None


def burn_notices(rows, now, sent=()):
    """Judge the last whole hour before `now`, per agent vs its own 48 h. rows {agent, hour, est_usd, woken}; returns
    [{agent, hour, rule, usd, baseline}]. Pure: no I/O, never raises or prints; bad rows and sent items are skipped."""
    import math
    from datetime import timedelta
    try:
        hours, H = {}, timedelta(hours=1)
        for r in rows if isinstance(rows, (list, tuple)) else ():
            a, h = (r.get("agent"), _burn_hour(r.get("hour"))) if isinstance(r, dict) else (None, None)
            u = r.get("est_usd") if isinstance(r, dict) else None
            if not a or not isinstance(a, str) or h is None or isinstance(u, bool) or not isinstance(u, (int, float)) \
                    or not math.isfinite(u) or u < 0:
                continue
            w, (su, sw) = r.get("woken"), hours.setdefault(a, {}).get(h, (0.0, False))
            w = True if w is True or sw is True else False if w is False and sw is False else None
            hours[a][h] = (su + u, w)
        judged = _burn_hour(now) - H
        quiet = set()
        for s in sent if isinstance(sent, (list, tuple, set)) else ():
            if isinstance(s, (list, tuple)) and len(s) == 3 and _burn_hour(s[2]) is not None \
                    and timedelta(0) <= judged - _burn_hour(s[2]) < BURN_QUIET_HOURS * H:
                quiet.add((s[0], s[1]))
        out = []
        for a, by in hours.items():
            usd = by.get(judged, (0.0, None))[0]
            hist = sorted(u for h, (u, _) in by.items() if judged - BURN_HISTORY_HOURS * H <= h < judged and u > 0)
            n, base = len(hist), None
            if n >= BURN_HISTORY_MIN:
                base = (hist[(n - 1) // 2] + hist[n // 2]) / 2
                hit = ["spike"] if usd >= max(BURN_SPIKE_TIMES * base, BURN_SPIKE_MIN_USD) else []
            else:
                hit = ["ceiling"] if usd >= BURN_CEILING_USD else []
            run = [by.get(judged - i * H, (0.0, None)) for i in range(BURN_IDLE_HOURS)]
            if all(u >= BURN_IDLE_USD and w is False for u, w in run):
                hit.append("idle")
            hour = judged.strftime("%Y-%m-%dT%H:00:00Z")
            out += [{"agent": a, "hour": hour, "rule": k, "usd": usd, "baseline": base}
                    for k in hit if (a, k) not in quiet]
        return out
    except Exception:
        return []
