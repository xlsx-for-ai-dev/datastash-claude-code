# Paths that take idempotency_key (x-live #502 and XLI-408): the plugin adds one when the caller sent none.
OUTBOX_KEYED = re.compile(r"^/api/v1/(agent/(rows|inbox|watches|hooks|result)|person/inbox)$")
OUTBOX_HANDOFF = "/api/v1/agent/handoff"  # a send takes the caller's own handoff_id (a UUID) the same way


def _outbox_slug(s):
    return PERSON_SLUG if person_slug(s) else s


def outbox_dir(s):
    return os.path.join(STATE, f"outbox-{_outbox_slug(s)}")


def _outbox_lock_path(s, what):
    return os.path.join(STATE, f"outbox-{_outbox_slug(s)}.{what}.lock")


def _outbox_refused_path(s):
    return os.path.join(STATE, f"outbox-{_outbox_slug(s)}.refused.json")


def _bare_path(path):
    return posixpath.normpath(urllib.parse.unquote(path.split("?", 1)[0])).rstrip("/").lower()


def outbox_keeps(method, path, body=None):
    """True for a write the outbox keeps when datastash can't be reached (a POST that is not a sign-in step, claim or beat,
    and whose body carries no proof or one-time code)."""
    if isinstance(body, dict) and OUTBOX_PROOF_FIELDS.intersection(body):
        return False
    return method == "POST" and fcntl is not None and not OUTBOX_NEVER.match(_bare_path(path))


def replay_safe(path, body):
    """The body with one retry key in it: idempotency_key on the paths that take it, handoff_id on a hand-off send (the
    caller's own is kept). Any other kept write is safe to send again by itself (it sets a state, or names its row)."""
    if not isinstance(body, dict):
        return body
    p = _bare_path(path)
    if OUTBOX_KEYED.match(p) and body.get("idempotency_key") in (None, ""):
        if p == "/api/v1/agent/hooks" and body.get("action") not in (None, "create"):
            return body
        return dict(body, idempotency_key="dso_" + uuid.uuid4().hex)
    if p == OUTBOX_HANDOFF and body.get("handoff_id") in (None, ""):
        return dict(body, handoff_id=str(uuid.uuid4()))
    return body


def unreachable(e):
    """Why datastash can't be reached (a short word), or None when it answered. A 5xx counts as not reached."""
    if isinstance(e, ApiError):
        return f"HTTP {e.status}" if e.status in UNREACHABLE_STATUSES else None
    if isinstance(e, urllib.error.URLError):
        r = getattr(e, "reason", None)
        return type(r).__name__ if isinstance(r, BaseException) else "no connection"
    if isinstance(e, (httpclient.HTTPException, OSError)):  # a timeout, a reset, a closed connection
        return type(e).__name__
    return None


class _OutboxLock:
    """flock on one lock file. wait=False: None when another process (or thread) holds it."""

    def __init__(self, s, what, wait=True):
        self.path, self.wait, self.fd = _outbox_lock_path(s, what), wait, None

    def __enter__(self):
        ensure_dirs()
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except OSError:
            os.close(self.fd)
            self.fd = None
        return self if self.fd is not None else None

    def __exit__(self, *a):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)


def outbox_entries(s):
    """The kept writes' file names, oldest first (each name is its place in line)."""
    try:
        names = os.listdir(outbox_dir(s))
    except OSError:
        return []
    return sorted(n for n in names if re.fullmatch(r"\d{16}\.json", n))


def outbox_put(s, method, path, body, why, accept=None, folder=None):
    """Keep one write at the end of the line (fsynced before this returns). Answers its place (1 = next to go out).
    accept: the Accept header it is sent with, when not the REST door's (the plugin's own chat save on /mcp).
    folder (XLI-612): a folder agent's write on the computer's sign-in: sent later as that folder (no key kept)."""
    ensure_dirs()
    d = outbox_dir(s)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)  # this user only, whatever made it before
    with _OutboxLock(s, "add"):
        have = outbox_entries(s)
        # The line number only grows: the next one after the newest kept or sent (a counter file survives an empty line).
        last = read_json(os.path.join(d, "next.json"), {}).get("n")
        n = max([int(have[-1][:16]) if have else 0, last if isinstance(last, int) else 0]) + 1
        write_private(os.path.join(d, "next.json"), json.dumps({"n": n}))
        rec = {"method": method, "path": path, "body": body, "kept_at": time.time(), "why": why}
        if accept:
            rec["accept"] = accept
        if folder:
            rec["folder"] = folder
        write_private(os.path.join(d, f"{n:016d}.json"), json.dumps(rec))
    log(_outbox_slug(s), f"outbox: kept {method} {path.split('?', 1)[0]} ({why}); {len(have) + 1} waiting")
    return len(have) + 1, n


def _outbox_refused(s, rec, status, body):
    """A kept write datastash refused when it was sent (a 4xx other than a key or busy answer): out of the line, and said
    once at the next call."""
    p = _outbox_refused_path(s)
    with _OutboxLock(s, "add"):
        cur = read_json(p, {}).get("items")
        items = cur if isinstance(cur, list) else []
        items.append({"path": str(rec.get("path", "")).split("?", 1)[0], "kept_at": rec.get("kept_at"), "status": status,
                      "code": str((body or {}).get("code") or (body or {}).get("error") or "")[:60],
                      "message": _clean((body or {}).get("message"), 300)})
        write_private(p, json.dumps({"items": items}))


def outbox_take_refused(s):
    """The refused kept writes not yet said, as plain lines (and forgets them)."""
    p = _outbox_refused_path(s)
    if fcntl is None or not os.path.exists(p):
        return []
    with _OutboxLock(s, "add"):
        items = read_json(p, {}).get("items")
        _drop(p)
    out = []
    for i in items if isinstance(items, list) else []:
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(i["kept_at"])) if isinstance(i.get("kept_at"), (int, float)) else "earlier"
        out.append(f"datastash note: a write kept while datastash could not be reached (POST {i.get('path')}, kept {when}) "
                   f"was refused when it was sent: HTTP {i.get('status')} {i.get('code') or ''}".rstrip()
                   + (f" ({i['message']})" if i.get("message") else "") + ". Nothing else was lost; send it again if it is still needed.")
    return out
