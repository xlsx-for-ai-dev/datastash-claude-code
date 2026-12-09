def read_lookups():
    rec = read_json(LOOKUPS_PATH, {})
    if not isinstance(rec, dict) or rec.get("day") != _today() or not isinstance(rec.get("counts"), dict):
        return {"day": _today(), "counts": {}}
    return rec


def count_lookup(who, shape):
    ensure_dirs()
    with StateLock("lookups"):
        rec = read_lookups()
        per = rec["counts"].get(who)
        if not isinstance(per, dict):
            per = rec["counts"][who] = {}
        n = per.get(shape)
        per[shape] = (n if isinstance(n, int) and not isinstance(n, bool) else 0) + 1
        write_private(LOOKUPS_PATH, json.dumps(rec))


def lookup_totals():
    """{service: (today's count over all agents, the agent that asked most)}."""
    tot, by = {}, {}
    for who, per in read_lookups()["counts"].items():
        if not isinstance(per, dict):
            continue
        for shape, n in per.items():
            svc = LOOKUP_TOOLS.get(str(shape).split(" ", 1)[0])
            if svc is None or not isinstance(n, int) or isinstance(n, bool):
                continue
            tot[svc] = tot.get(svc, 0) + n
            by.setdefault(svc, {})[who] = by.get(svc, {}).get(who, 0) + n
    return {s: (n, max(sorted(by[s]), key=lambda w: by[s][w])) for s, n in tot.items()}


def read_offers():
    rec = read_json(LOOKUP_OFFERS_PATH, {})
    return {k: v for k, v in rec.items() if isinstance(v, dict)} if isinstance(rec, dict) else {}


def set_offer(service, **fields):
    ensure_dirs()
    with StateLock("lookup-offers"):
        rec = read_offers()
        cur = dict(rec.get(service) or {})
        cur.update(fields, at=int(time.time()))
        rec[service] = cur
        write_private(LOOKUP_OFFERS_PATH, json.dumps(rec))
