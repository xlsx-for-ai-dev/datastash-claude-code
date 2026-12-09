# XLI-509 r2 (H1): ONLY the uninstall pick's own lines (its list, a refusal, its result) reach the model, never any other
# line the plugin shows the person (a fleet key, a sign-in step, an answer), and never a secret: a line with anything
# key-shaped in it is never saved or sent, whatever its kind.
SECRET_SHAPES_RE = re.compile(r"(?:ldgr|dsfk|sk|rk|pk|whsec|xoxb|ghp|gho|github_pat)_[A-Za-z0-9_\-]{8,}", re.I)


def _shown_path(sid):
    return os.path.join(STATE, f"pick-shown-{sid}.json")


def shown_ai(text):
    if not isinstance(text, str) or SECRET_SHAPES_RE.search(text):
        return None
    text = re.sub(r"\s+", " ", _plain_typed(text)).strip()[:SHOWN_MAX]
    return SHOWN_AI.format(text=text.replace('"', "'")) if text else None


def remember_pick(sid, text):
    """XLI-509 D7: one uninstall pick line (the list, a refusal, the result) the plugin showed the person while no model
    turn ran (a blocked prompt, the checker's step): the model gets it at the next tool call or prompt. Only the uninstall
    pick's callers call this (r2, H1); a key-shaped line is never saved."""
    if not sid or not re.fullmatch(SID_RE, sid) or not isinstance(text, str) or not text.strip():
        return
    if SECRET_SHAPES_RE.search(text):
        return
    rec = read_json(_shown_path(sid), {})
    lines = rec.get("lines") if isinstance(rec, dict) and isinstance(rec.get("lines"), list) else []
    ensure_dirs()
    write_private(_shown_path(sid), json.dumps({"lines": (lines + [text])[-10:], "at": time.time()}))


def take_shown(sid):
    """XLI-509 D7: the note for those lines, once (fresh ones only), else None."""
    if not sid or not re.fullmatch(SID_RE, sid) or not os.path.exists(_shown_path(sid)):
        return None
    rec = read_json(_shown_path(sid), {})
    _drop(_shown_path(sid))
    at = rec.get("at") if isinstance(rec, dict) else None
    lines = [x for x in (rec.get("lines") or []) if isinstance(x, str)] if isinstance(rec, dict) else []
    if not lines or not isinstance(at, (int, float)) or time.time() - at > CMD_MAX_AGE:
        return None
    return shown_ai("\n".join(lines))


def vis_refused_line(text, lst):
    """The one line for a refused make <names> private/public: which name failed. Nothing was changed."""
    why = pick_refused_why(text, lst, None, reserved=False)
    if why and _way_out(text, lst, None, False):
        return VIS_OLD_LINE.format(why=why)
    return VIS_REFUSED_LINE.format(why=why) if why else VIS_PICK_LINE


def _cmd_path(sid):
    return os.path.join(STATE, f"command-{sid}.json")


def load_cmd(sid):
    rec = read_json(_cmd_path(sid), None) if sid else None
    at = rec.get("at") if rec else None
    return rec if isinstance(at, (int, float)) and time.time() - at <= CMD_MAX_AGE else None


def save_cmd(sid, rec):
    ensure_dirs()
    if "desktop" not in rec:  # XLI-420: read in the hook that first records the person's command
        rec["desktop"] = desktop_host_proven()
    write_private(_cmd_path(sid), json.dumps(rec))
    write_private(_turn_path(sid, ".cmd"), "1")  # this turn is the person's datastash command (no status reminder)
