def raise_notice(cause, text):
    """Record a cause (kept as it is when it is already there, told or not: once per cause until it is fixed)."""
    try:
        with _NoticeLock():
            n = _read_notices()
            if cause in n:
                return True
            n[cause] = {"text": text, "shown": False, "at": int(time.time())}
            write_private(NOTICES_FILE, json.dumps(n))
            return True
    except OSError:
        return False


AGENT_WAITING = "agent_waiting_for_person"


def take_notices(causes):
    """The lines of these causes not told yet, now marked told (under one lock, so two hooks never both tell one)."""
    out = []
    try:
        with _NoticeLock():
            n = _read_notices()
            for c in causes:
                if c in n and not n[c]["shown"]:
                    n[c]["shown"] = True
                    out.append(n[c]["text"])
            if out:
                write_private(NOTICES_FILE, json.dumps(n))
    except OSError:
        return []
    return out


def clear_notices(causes):
    """The causes are fixed: remove them (told again only if they come back)."""
    try:
        with _NoticeLock():
            n = _read_notices()
            gone = [c for c in causes if c in n]
            for c in gone:
                del n[c]
            if gone:
                write_private(NOTICES_FILE, json.dumps(n))
    except OSError:
        pass
