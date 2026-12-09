def _ds_which(name, cwd):
    """The real path of the program bash runs for a bare NAME (PATH order, first executable file), or None: not found,
    or a relative PATH entry ("", ".", ./bin, node_modules/.bin, ~...) holds it first (a file a repo can ship), or a
    relative entry can't be checked (no cwd)."""
    for e in _ds_session_path():
        if not os.path.isabs(e):
            if e.startswith("~") or not isinstance(cwd, str) or not os.path.isabs(cwd):
                return None  # can't tell what this entry holds
            cand = os.path.join(cwd, e or ".", name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return None  # a relative entry wins: never the plugin's own
            continue
        cand = os.path.join(e, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return os.path.realpath(cand)
    return None


def ds_path_relative():
    """1.0.90 (XLI-517 a): True when the session's PATH has any relative or empty entry ("", ".", ./bin, ~...): what bash
    runs then depends on the folder it runs in, so the status line is never approved by itself (the normal prompt)."""
    try:
        return any(not os.path.isabs(e) for e in _ds_session_path())
    except Exception:  # noqa: BLE001  can't tell: as if it had one
        return True


def _ds_inside(path, cwd):
    """1.0.90 (XLI-517 a): True when a real path lies in the call's folder or the session's project folder (a file a repo
    can ship), never counting the home folder or / as such a folder."""
    if not isinstance(path, str):
        return False
    skip = {"/", os.path.realpath(HOME)}
    for root in (cwd, os.environ.get("CLAUDE_PROJECT_DIR")):
        if isinstance(root, str) and os.path.isabs(root):
            r = os.path.realpath(root)
            if r not in skip and (path == r or path.startswith(r.rstrip("/") + "/")):
                return True
    return False


def _ds_python_ok(cwd):
    """1.0.90 (XLI-517 a): the python3 the command's launcher starts (#!/usr/bin/env python3: PATH order) is found
    through absolute entries and is not a file in the call's or the project's folder."""
    py = _ds_which("python3", cwd)
    return py is not None and not _ds_inside(py, cwd)


def _ds_head(cmd):
    """The part of a command that runs the datastash command: after a printf/echo feed or a `cat <<'X' |` heredoc, or
    before a trailing `<<'X'`."""
    cmd = cmd.strip(" ")
    m = _CLEAN_DS_HEREDOC.fullmatch(cmd)
    if m:
        return (m.group(2) if m.group(1) else m.group(3)).strip(" ")
    m = _CLEAN_DS_FEED.fullmatch(cmd)
    return m.group(2).strip(" ") if m else cmd


def ds_program_own(cmd, cwd=None):
    """1.0.89 review: which program a datastash-command line runs. None: the line is not spelled as the datastash command
    at all. True: it runs this plugin's own command (a bare `datastash` that PATH, read as bash reads it in the call's
    cwd, finds as this copy's launcher or script; the one "${CLAUDE_PLUGIN_ROOT}" spelling with the root this plugin's;
    or this copy's command by its absolute path; with python3 in front only when python3 is not found through a relative
    PATH entry). False for anything else: another `datastash` first on PATH (a repo's), a relative PATH entry that would
    win, a path that isn't this copy's, or anything it can't tell."""
    try:
        if not isinstance(cmd, str):
            return None
        head = _ds_head(cmd)
        m = _CLEAN_DS_PREFIX.match(head)
        if m:
            spelled = m.group(0)
            if not _ds_python_ok(cwd):
                return False  # 1.0.90 (XLI-517 a): python3 in front, or the script's own #! line, finds a repo's python3
            if spelled in DS_COMMAND_NAMES:
                # 1.0.90 (XLI-517 a): and the python3 its launcher starts is not a repo's
                return _ds_which(spelled, cwd) in _ds_own_files() and _ds_python_ok(cwd)
            own_root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
            root = os.environ.get("CLAUDE_PLUGIN_ROOT") or own_root
            return os.path.isabs(root) and os.path.realpath(root) == own_root
        toks = []
        pos = 0
        while len(toks) < 2:
            while head.startswith(" ", pos):
                pos += 1
            w = _CLEAN_WORD.match(head, pos)
            if w is None:
                break
            toks.append("".join(p.group(1) if p.group(1) is not None else p.group(2) if p.group(2) is not None
                                else p.group(0) for p in _CLEAN_PIECE.finditer(w.group(0))))
            pos = w.end()
        py = toks[:1] == ["python3"]
        prog = toks[1] if py and len(toks) > 1 else toks[0] if toks and not py else None
        if prog is None or not prog.startswith("/"):
            return None
        own = os.path.realpath(prog) in _ds_own_files()
        if os.path.basename(prog) not in DS_COMMAND_NAMES and not own:
            return None
        return own and _ds_python_ok(cwd)  # 1.0.90 (XLI-517 a): python3 in front or the launcher's own #! line alike
    except Exception:  # noqa: BLE001  can't tell: never the plugin's own
        return False


# XLI-477 (owner 11-28): the datastash command is never refused. Any run of it alone, in plain words and quoted
# literals (no shell operator, $, backtick or glob), optionally with " 2>&1", fed by one single-quoted literal through
# printf or echo, or by a heredoc whose delimiter is quoted (bash keeps its body literal). Nothing else runs with it.
_CLEAN_DS_FEED = re.compile(r"(?:printf '%s(?:\\n)?'|echo(?: -n)?) '([^']*)' \| (.+)", re.S)
_CLEAN_DS_HEREDOC = re.compile(r"(?:cat <<'([A-Za-z_][A-Za-z0-9_]{0,30})' \| ([^\n]+)|([^\n]+?) <<'([A-Za-z_][A-Za-z0-9_]{0,30})')"
                               r"\n(.*)\n([A-Za-z_][A-Za-z0-9_]{0,30})\n?", re.S)


def _clean_mask_literals(cmd, fill="''"):
    """The command with each single-quoted literal emptied (or replaced by fill), read left to right as bash does (a
    quote inside double quotes is refused: the check's double-quoted words hold plain characters only), or None when a
    quote is left open."""
    out, i, n = [], 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c == "'":
            j = cmd.find("'", i + 1)
            if j < 0:
                return None
            out.append(fill)
            i = j + 1
        elif c == '"':
            j = cmd.find('"', i + 1)
            if j < 0 or "'" in cmd[i + 1:j]:
                return None
            out.append(cmd[i:j + 1])
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


# XLI-477 review H1: only these subcommands, the ones a person or an agent runs by hand. Never a hook entry point
# (Claude Code's hooks and the plugin's own background starts: check, listen, end, prompt, agent-tool, status-check,
# map-refresh, status-send, chat-save, time-per-card hook/run/setup, heartbeat run, login --start/--poll, outbox-send,
# dds write), the typed checker (status-verify) or the connector's token helper. An allow-list: a
# subcommand not named here (a new one, a typo datastash would read as another) is never read as a by-hand one.
CLEAN_DS_MAIN_OK = frozenset((
    "help", "-h", "--help", "doctor", "where", "file", "status", "status-set", "keep", "api", "share", "timer", "timers",
    "allow", "disallow", "repeat", "repeats", "estimate", "estimates", "lookups", "week", "fingerprint", "ci-report",
    "eval-report", "xlsx-test", "heartbeat", "off", "remember", "skills-sync", "self-check", "setup-row", "self-update",
    "dds-update", "dds", "main", "list", "read", "filter", "unfilter", "reply", "send", "login", "logout", "computers",
    "computer", "fleet-key", "fetch", "link", "watch", "time-per-card", "jobs",
))
CLEAN_DS_NOT_ARGS = {"time-per-card": ("hook", "run", "setup"), "heartbeat": ("run",), "login": ("--start", "--poll"),
                     "dds": ("write",), "jobs": ("hook", "clean-tab")}  # the hook and background forms of a by-hand command


def clean_ds_main_ok(words):
    """True when the datastash command's own words (after --agent NAME) name a by-hand subcommand (CLEAN_DS_MAIN_OK)."""
    if words is None:
        return False
    if not words:
        return True  # `datastash` alone prints the help
    if words[0] not in CLEAN_DS_MAIN_OK:
        return False
    if words[0] in CLEAN_DS_NOT_ARGS and len(words) > 1:
        return "~" not in words[1] and words[1] not in CLEAN_DS_NOT_ARGS[words[0]]
    return True


def own_status_set_call(inp):
    """XLI-518: True for a PreToolUse Bash call (foreground) that is exactly one run of `datastash status-set` (a "-" body
    from a printf or echo of one single-quoted literal or a quoted heredoc, or --same; --project DIR allowed; never
    --agent), read by clean_ds_command_ok. The plugin then answers "allow", so the agent's
    own status line never waits for a permission dialog. Anything else, or anything it can't read: False."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse" or inp.get("tool_name") != "Bash":
        return False
    ti = inp.get("tool_input")
    if not isinstance(ti, dict) or ti.get("run_in_background") or set(ti) - {"command", "description", "timeout"}:
        return False
    cmd = ti.get("command")
    if not isinstance(cmd, str) or "status-set" not in cmd or "--agent" in cmd or not clean_ds_command_ok(cmd):
        return False
    words = _clean_ds_command_words(cmd)
    if not words or words[0] != "status-set":
        return False
    if ds_path_relative():
        return False  # 1.0.90 (XLI-517 a): any relative or empty PATH entry: the normal prompt, never an allow
    if ds_program_own(cmd, inp.get("cwd")) is not True:
        return False  # 1.0.89 review: only this plugin's own command, never a `datastash` a repo ships on PATH
    rest = words[1:]
    while rest:
        if rest[0] in ("-", "--same"):
            rest = rest[1:]
        elif rest[0] == "--project" and len(rest) > 1 and not rest[1].startswith("-"):
            rest = rest[2:]
        else:
            return False
    return "-" in words or "--same" in words


def _clean_ds_command_words(cmd):
    """The datastash command's own words (each single-quoted literal read as "~") of a command clean_ds_command_ok
    accepts, else None."""
    cmd = cmd.strip(" ")
    m = _CLEAN_DS_HEREDOC.fullmatch(cmd)
    if m:
        cmd = (m.group(2) if m.group(1) else m.group(3)).strip(" ")
    else:
        m = _CLEAN_DS_FEED.fullmatch(cmd)
        if m:
            cmd = m.group(2).strip(" ")
    if cmd.endswith(" 2>&1"):
        cmd = cmd[:-5].rstrip(" ")
    masked = _clean_mask_literals(cmd, fill="'~'")
    return _clean_ds_words(masked) if masked is not None else None


def clean_ds_command_ok(cmd):
    """True for one run of the datastash command (see above) with a by-hand subcommand (CLEAN_DS_MAIN_OK); anything it
    can't read is False."""
    try:
        if not isinstance(cmd, str) or len(cmd) > 60000:
            return False
        cmd = cmd.strip(" ")
        m = _CLEAN_DS_HEREDOC.fullmatch(cmd)
        if m:
            delim, head = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
            body = m.group(5)
            if m.group(6) != delim or ("\n" + body + "\n").find("\n" + delim + "\n") != -1:
                return False  # the body must not end the heredoc early (anything after it would run)
            cmd = head.strip(" ")
        else:
            m = _CLEAN_DS_FEED.fullmatch(cmd)
            if m:
                cmd = m.group(2).strip(" ")
        if cmd.endswith(" 2>&1"):
            cmd = cmd[:-5].rstrip(" ")
        # bash keeps a single-quoted literal as it is ($, `, !, # included): read the shape with each literal emptied
        masked = _clean_mask_literals(cmd)
        if masked is None or not re.fullmatch(r"[\x20-\x7e]+", masked):
            return False
        if _clean_ds_words(masked) is None:
            return False
        # which subcommand runs: each literal read as "~" (never part of a subcommand's name or a hook word), so a quoted
        # piece can't make datastash read a hook entry point the check took for another word ('status-'send)
        return clean_ds_main_ok(_clean_ds_words(_clean_mask_literals(cmd, fill="'~'")))
    except Exception:  # noqa: BLE001  can't tell: not this
        return False
