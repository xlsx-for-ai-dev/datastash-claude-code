def _standby_names_of(s):
    """A session waiting in standby for agent `s` (XLI-374): it was started as that agent."""
    try:
        names = os.listdir(STATE)
    except OSError:
        return []
    pat = AGENT_STANDBY_RE.format(s=re.escape(s))
    return [f for f in names if re.fullmatch(pat, f)]


def _enrolled_names_of(s):
    """Folders a session bound to agent `s` (its own install's session record): it was used as that agent."""
    try:
        names = os.listdir(STATE)
    except OSError:
        return []
    got = []
    for f in names:
        m = re.fullmatch(r"session-agent-(" + SID_RE + r")\.json", f)
        rec = read_json(_session_agent_path(m.group(1)), None) if m else None
        if isinstance(rec, dict) and rec.get("slug") == s:
            got.append(f)
    return got


INBOX_SENT_PATH = "/api/v1/agent/inbox/sent"  # ?workbook_id&limit: the messages the key's own agent sent
SPARE_PAGES = 25  # status and event-log pages read per check; a longer log: can't tell, so the spare stays
SPARE_CHECK_RETRY = 24 * 3600  # an inconclusive or used answer: looked at again at most once a day


def _spare_check_path(s):
    return os.path.join(STATE, f"spare-check-{s}.json")
