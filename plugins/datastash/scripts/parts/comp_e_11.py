TRK_ERRORS = (OSError, ValueError, KeyError, TypeError, urllib.error.URLError, httpclient.HTTPException,
              subprocess.SubprocessError)


def trk_upsert(comments, update, create, body):
    """The card's ONE titled comment: edit the first that starts with the title (only when its text changed), else add
    one. Returns "same", "updated" or "added"."""
    for cid, text in comments:
        if isinstance(text, str) and text.lstrip().startswith(EST_COMMENT_TITLE):
            if text.strip() == body.strip():
                return "same"
            update(cid, body)
            return "updated"
    create(body)
    return "added"


def _trk_github(card):
    """(comments, update, create, closed) for a GitHub issue (#12 or owner/repo#12), or None."""
    gh = TRK_GH_RE.fullmatch(card)
    repo = (gh.group(1) or _trk_repo()) if gh else None
    if not repo:
        return None
    base, num = f"repos/{repo}/issues", gh.group(2)
    got, page = [], 1
    while True:
        part = _trk_gh([f"{base}/{num}/comments?per_page=100&page={page}"])
        part = [c for c in part if isinstance(c, dict)] if isinstance(part, list) else []
        got += part
        if len(part) < 100:
            break
        page += 1
    closed = (_trk_gh([f"{base}/{num}"]) or {}).get("state") == "closed"
    return ([(c.get("id"), c.get("body")) for c in got],
            lambda cid, b: _trk_gh(["-X", "PATCH", f"{base}/comments/{int(cid)}"], {"body": b}),
            lambda b: _trk_gh(["-X", "POST", f"{base}/{num}/comments"], {"body": b}), closed)


def _trk_linear_card(card):
    q = ("query($id:String!,$after:String){issue(id:$id){id state{type} comments(first:100,after:$after){nodes{id body} "
         "pageInfo{hasNextPage endCursor}}}}")
    issue = _trk_linear(q, {"id": card, "after": None}).get("issue") or {}
    if not issue.get("id"):
        return None
    nodes, info = list((issue.get("comments") or {}).get("nodes") or []), (issue.get("comments") or {}).get("pageInfo") or {}
    while info.get("hasNextPage") and info.get("endCursor"):
        more = (_trk_linear(q, {"id": card, "after": info["endCursor"]}).get("issue") or {}).get("comments") or {}
        nodes += more.get("nodes") or []
        info = more.get("pageInfo") or {}
    closed = (issue.get("state") or {}).get("type") in ("completed", "canceled")
    return ([(c.get("id"), c.get("body")) for c in nodes if isinstance(c, dict)],
            lambda cid, b: _trk_linear("mutation($id:String!,$b:String!){commentUpdate(id:$id,input:{body:$b}){success}}",
                                       {"id": cid, "b": b}),
            lambda b: _trk_linear("mutation($i:String!,$b:String!){commentCreate(input:{issueId:$i,body:$b}){success}}",
                                  {"i": issue["id"], "b": b}), closed)


def _trk_jira_card(card):
    comments, start = [], 0
    while True:
        got = _trk_jira("GET", f"/rest/api/2/issue/{card}/comment?startAt={start}&maxResults=100")
        part = [c for c in (got.get("comments") or []) if isinstance(c, dict)]
        comments += part
        start += len(part)
        total = got.get("total") if isinstance(got.get("total"), int) else start
        if not part or start >= total:
            break
    st = (((_trk_jira("GET", f"/rest/api/2/issue/{card}?fields=status") or {}).get("fields") or {}).get("status") or {})
    closed = (st.get("statusCategory") or {}).get("key") == "done"
    return ([(c.get("id"), c.get("body")) for c in comments],
            lambda cid, b: _trk_jira("PUT", f"/rest/api/2/issue/{card}/comment/{cid}", {"body": b}),
            lambda b: _trk_jira("POST", f"/rest/api/2/issue/{card}/comment", {"body": b}), closed)


def _trk_which():
    """XLI-1490: the person's tracker: env PT_TRACKER, else the PT_TRACKER= line of $PT_KIT_CONF, else of the installed kit's conf, else ~/pt-kit.conf."""
    name = os.environ.get("PT_TRACKER")
    for conf in (os.environ.get("PT_KIT_CONF"), os.path.join(os.path.expanduser("~"), "bin", "pt-kit", "pt-kit.conf"), os.path.join(os.path.expanduser("~"), "pt-kit.conf")):
        if name is not None or not conf:
            continue
        try:
            with open(conf, encoding="utf-8", errors="replace") as f:
                name = next((l.split("=", 1)[1].strip().strip("\"'") for l in f if l.startswith("PT_TRACKER=")), None)
        except OSError:
            pass
    return (name or "").strip()


def trk_one(card):
    """XLI-1490: ONE read of ONE card from the person's tracker: {"tracker_state": "done"|"open", "title": str[:120]}, or {}
    (no tracker chosen, no login, a bad id, or any failure). Never raises, never prints."""
    if not isinstance(card, str) or not re.fullmatch(r"[A-Z][A-Z0-9]{1,9}-[0-9]{1,9}", card):
        return {}
    which = _trk_which().lower()
    try:
        if which == "linear":
            issue = _trk_linear("query($id:String!){issue(id:$id){title state{type}}}", {"id": card}, timeout=5).get("issue")
            title, done = issue["title"], issue["state"]["type"] in ("completed", "canceled")
        elif which == "jira":
            fields = _trk_jira("GET", f"/rest/api/2/issue/{card}?fields=status,summary", timeout=5)["fields"]
            title, done = fields["summary"], fields["status"]["statusCategory"]["key"] == "done"
        else:
            return {}
        return {"tracker_state": "done" if done else "open", "title": str(title)[:120]} if isinstance(title, str) else {}
    except TRK_ERRORS:
        return {}
    except (AttributeError, IndexError):
        return {}
