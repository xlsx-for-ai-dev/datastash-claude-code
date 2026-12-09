def _view_path(sid):
    return os.path.join(STATE, f"status-view-{sid}.json")


def _prompts_path(sid):
    return os.path.join(STATE, f"status-prompts-{sid}.json")


def prompt_count(sid):
    v = read_json(_prompts_path(sid), {}).get("n") if sid else None
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def count_prompt(sid):
    """UserPromptSubmit: one more prompt in this session (lists expire after VIEW_MAX_PROMPTS of them)."""
    if not sid:
        return
    try:
        ensure_dirs()
        write_private(_prompts_path(sid), json.dumps({"n": prompt_count(sid) + 1}))
    except OSError:
        pass


def save_view(sid, wb, numbers):
    """What this session just showed the person: the numbered list. It replaces any earlier view: only the most recent
    one is used for "full context of N" and "do N"."""
    if not sid:
        return
    try:
        ensure_dirs()
        write_private(_view_path(sid), json.dumps({"workbook_id": wb, "at": time.time(), "prompt_n": prompt_count(sid),
                                                   "numbers": numbers}))
    except OSError:
        pass
