def _jsonl_tail(path, limit=512 * 1024):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - limit))
            data = f.read()
    except OSError:
        return []
    out = []
    for line in data.decode("utf-8", "replace").splitlines()[1 if size > limit else 0:]:
        try:
            v = json.loads(line)
        except ValueError:
            continue
        if isinstance(v, dict):
            out.append(v)
    return out


def _texts(content):
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)]
    return []


def _checks_pending(sid, kinds, before=None):
    """A check of these kinds is waiting for this session (before: only one handed over before that time)."""
    for n in os.listdir(STATE):
        if n.startswith("status-pending-"):
            r = read_json(os.path.join(STATE, n), {}) or {}
            if r.get("sid") == sid and r.get("kind") in kinds and \
                    (before is None or not isinstance(r.get("at"), (int, float)) or r["at"] < before):
                return True
    return False
