def _reach():
    """None when https://getdatastash.com answers (any HTTP answer), else a short reason."""
    try:
        http("GET", "/", timeout=8, accept="text/html")
        return None
    except ApiError:
        return None
    except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        r = getattr(e, "reason", None)
        return re.sub(r"[^A-Za-z0-9 _.:\-]", "", str(r if r is not None else type(e).__name__))[:80] or "no answer"


def auto_setup_check(project, me=None, stream=None, once=False):
    """The automatic check: one AI-facing line per problem found, nothing on a healthy machine. With once, at most once
    per session (needs a session id)."""
    try:
        if once:
            sid = (me or {}).get("sid")
            if not sid:
                return
            mark = os.path.join(STATE, f"setup-checked-sid-{sid}")
            if os.path.exists(mark):
                return
            ensure_dirs()
            write_private(mark, json.dumps({"at": int(time.time())}))
        for f in setup_findings(project, me=me):
            print(finding_line(f), file=stream or sys.stdout)
    except Exception:
        pass
