def fetch_page(agent, key, cursor, wait, timeout=None, beat=None):
    """One page of what the listener watches. beat (XLI-473, an agent's main poll only): {"project": folder name or
    None}; the read asks datastash to count it as the presence heartbeat, and beat["last_seen"] is set to the answer's
    last_seen when datastash recorded it (an older datastash, or a braked beat, answers none)."""
    path, params, field = watch_spec(agent)
    q = dict(params)
    if cursor is not None:
        q["after"] = cursor
    if wait:
        q["wait"] = str(wait)
    if beat is not None and not is_person(agent):
        q["beat"] = "1"
        if beat.get("project"):
            q["project"] = beat["project"]
    out = api_json("GET", path + "?" + urllib.parse.urlencode(q), key, timeout=timeout or (wait or 0) + 20)
    items = out.get(field)
    if not isinstance(items, list) or not isinstance(out.get("cursor"), (str, int)):
        raise ApiError(200, {"error": "unexpected_answer"})
    if beat is not None and isinstance(out.get("last_seen"), str) and out["last_seen"]:
        beat["last_seen"] = out["last_seen"]
    if is_person(agent):
        # Asks and alerts the person's filters hide still wake the session, as a count (a filter never hides a blocker).
        hidden = out.get("hidden") if isinstance(out.get("hidden"), dict) else {}
        ids = hidden.get("blocker_message_ids") if isinstance(hidden.get("blocker_message_ids"), list) else []
        items = items + [{"source": "hidden", "message_id": i} for i in ids if isinstance(i, int)]
    return items, str(out["cursor"]), bool(out.get("more"))
