def _jobs_start(agent, now, inp=None):
    """SessionStart: the board from this computer's files, the died ones ended; and, once, the delete of 1.0.83's tab
    started in the background (never waited on)."""
    s = agent["slug"]
    running, died, _fin = jobs_board(agent, mark=True, now=now)
    if os.path.exists(_jobs_path(s)) and not _jobs_net_off() and _jobs_clean_due(s):
        try:
            spawn_detached([sys.executable, os.path.realpath(__file__), "jobs", "clean-tab", s], HOME)
        except OSError as e:
            log(s, f"jobs: old tab delete not started ({type(e).__name__}); tried again at the next session start")
            _jobs_update(s, lambda st: st.pop("clean_at", None) is not None)
    _jobs_tidy(s, now)
    if inp is not None:
        helper_died(inp, died)  # XLI-1280 P
    return jobs_board_text(running, died, now)


def _jobs_tidy(s, now):
    """Ended jobs leave this computer's file after JOBS_DROP_SECONDS."""
    def fn(st):
        old = [j for j, r in st["jobs"].items() if not isinstance(r, dict) or (
            _jobs_num(r.get("ended")) and now - r["ended"] > JOBS_DROP_SECONDS)]
        for j in old:
            del st["jobs"][j]
        return bool(old)
    _jobs_update(s, fn)
