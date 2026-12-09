def _changed_ok(ch):
    return (isinstance(ch, dict) and isinstance(ch.get("head"), str) and isinstance(ch.get("lines"), list)
            and bool(ch["lines"]) and all(isinstance(x, str) for x in ch["lines"]))


def changed_lines(c, now):
    """XLI-306: the server's "Changed in the last hour" lines (from the services' events), head first; [] when there
    are none or the read that brought them is over an hour old."""
    ch = c.get("changed") if isinstance(c, dict) else None
    if not _changed_ok(ch) or not _num_ok(ch.get("at")) or now - ch["at"] > CHANGED_MAX_AGE:
        return []
    lines = [x for x in (_clean(v, 300) for v in ch["lines"]) if x]
    return [_clean(ch["head"], 80) or "Changed in the last hour"] + lines if lines else []


def cmd_lookups(args):
    """datastash lookups: today's repeated outside lookups on this computer (shapes and counts only) and what datastash
    keeps. datastash lookups steps SERVICE: the setup steps of that feed (after the person's "do K"), as data."""
    if args[:1] == ["steps"] and len(args) == 2 and args[1] in FEED_SERVICES:
        svc = args[1]
        deadline = time.time() + LOOKUP_STEPS_WAIT
        while True:
            rec = read_json(_steps_path(svc), None)
            state = (read_offers().get(svc) or {}).get("state")
            if (isinstance(rec, dict) and rec.get("state") == state) or state in ("failed", None) or time.time() > deadline:
                break
            time.sleep(0.5)
        if not isinstance(rec, dict) or rec.get("state") != state:
            print(f"No {LOOKUP_LABEL[svc]} feed was set up on this computer"
                  + (" (the setup failed; the status offers it again)." if state == "failed" else
                     " yet. It is set up only after the person types \"do N\" on the status offer."))
            return 1
        print("\n".join(_framed_block([json.dumps(rec.get("steps") or {}, indent=1)],
                                       what=f"Setup steps of the {LOOKUP_LABEL[svc]} feed, from datastash")))
        return 0
    if args:
        die("usage: datastash lookups [steps github|linear|jira]")
    offers = read_offers()
    tot = lookup_totals()
    for svc in LOOKUP_LABEL:
        n = tot.get(svc, (0, None))[0]
        state = (offers.get(svc) or {}).get("state") or ("not offered yet" if n <= LOOKUP_OFFER_AFTER else "to offer")
        print(f"{LOOKUP_LABEL[svc]}: asked {n} times today; {state}")
    return 0
