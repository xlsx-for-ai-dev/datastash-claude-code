def est_recalc_typed(rec, now=None):
    """The checker, after the person's own typed **DDS estimate recalc** [since DATE] (find_typed: their typed entry,
    fresh, used once): this agent's learning starts fresh there. The line for the person."""
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    aid = d.get("agent_id")
    got = est_recalc_kind(rec.get("prompt"), now)
    if rec.get("kind") != EST_RECALC_KIND or got is None or not isinstance(aid, str) \
            or not re.fullmatch(GRANT_ID_RE, aid.lower()):
        return []
    if got[1] is None:
        return [EST_RECALC_BAD_DATE]
    cwd = d.get("cwd") if isinstance(d.get("cwd"), str) else None
    if not est_recalc_set(aid, got[1], now, est_setup(rec.get("tp"), cwd)):
        return [EST_RECALC_FAILED]
    day = _est_local(got[1] + 43200)[0]
    return [EST_RECALC_DONE.format(day=f"{day.strftime('%b')} {day.day}")]


# --- the person's own tracker, with this computer's own login (nothing kept on datastash, no new keys): GitHub with the
# gh command's login, Linear with LINEAR_API_KEY, Jira with JIRA_BASE_URL + JIRA_EMAIL + JIRA_API_TOKEN. A value only ever
# goes to its own tracker and is never printed. Every page of comments is read, so the one titled comment is always found.
TRK_GH_RE = re.compile(r"(?:([\w.-]+/[\w.-]+))?#(\d{1,9})")
TRK_LINEAR_URL = "https://api.linear.app/graphql"


class _TrkNoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # XLI-1490: the key is never re-sent anywhere else
        raise OSError("redirect; not followed")


_trk_opener = _LazyOpener(_TrkNoRedirect())


def _trk_json(method, url, headers, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json", "User-Agent": USER_AGENT, **headers}
    if data is not None:
        h["Content-Type"] = "application/json"
    with _trk_opener.open(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout) as r:
        text = r.read().decode("utf-8", "replace")
    return json.loads(text) if text.strip() else {}


def _trk_gh(args, body=None, timeout=30):
    if os.environ.get("DATASTASH_NO_NETWORK") == "1" or not shutil.which("gh"):
        raise OSError("no gh here")
    p = subprocess.run(["gh", "api", *args] + (["--input", "-"] if body is not None else []), capture_output=True,
                       text=True, timeout=timeout, input=json.dumps(body) if body is not None else None)
    if p.returncode != 0:
        raise OSError("gh refused")
    return json.loads(p.stdout) if p.stdout.strip() else {}


def _trk_repo():
    if os.environ.get("DATASTASH_NO_NETWORK") == "1" or not shutil.which("gh"):
        return None
    try:
        p = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], capture_output=True,
                           text=True, timeout=20, cwd=session_here())
    except (OSError, subprocess.SubprocessError):
        return None
    r = p.stdout.strip()
    return r if p.returncode == 0 and re.fullmatch(r"[\w.-]+/[\w.-]+", r) else None
