def approval_url(body):
    """The /confirm link of a person_approval_needed answer when it is datastash's own page, else None."""
    if not isinstance(body, dict) or (body.get("code") or body.get("error")) != "person_approval_needed":
        return None
    url = body.get("approve_url")
    if isinstance(url, str) and url.startswith(ORIGIN + "/") and re.fullmatch(r"[\x21-\x7e]{1,300}", url):
        return url
    return None


NO_TOKEN_NOW = ("this computer is signed in to datastash, but datastash could not be reached just now; try again in a "
                "minute (never run datastash login again for this)")
LOGIN_STEP = ('this computer has no datastash main sign-in, and datastash does not start one from here any more; nothing '
              'changed. Tell the person in one plain line: an agent session needs no sign-in, they type /datastash:install '
              'there.')


# The tool-call recorder (PM ruling 11-19): any tool call that could carry datastash content records the session as an
# agent, never main. It never guesses names: (a) an MCP server whose name contains "datastash" (any case); (b) an MCP
# server whose configured URL host is getdatastash.com or a subdomain (user and project MCP configs); (c) a Bash call
# that runs this plugin's datastash command or touches its files, except the person's own "datastash main" steps; (d) a
# WebFetch to getdatastash.com. Default-deny: when it can't tell (unreadable input, an MCP server it can't find in any
# config, such as a claude.ai connector), it records the session as an agent.
DATASTASH_HOST = "getdatastash.com"
# The person's own switch-on steps, run in a fresh session before it is main: only these exact one-command forms.
_DS_CMD = r"(?:python3\s+)?(?:\"\$\{CLAUDE_PLUGIN_ROOT\}/(?:bin|scripts)/datastash\"|['\"]?[^\s'\";&|`$()<>{}]*datastash['\"]?)"
MAIN_STEP_RE = re.compile(r"\s*(?:printf\s+'%s\\n'\s+'dsmk_[A-Za-z0-9_\-]{6,200}'\s*\|\s*" + _DS_CMD + r"\s+main\s+--key\s+-"
                          r"|" + _DS_CMD + r"\s+main(?:\s+--on|\s+--workbook\s+[0-9a-fA-F\-]{36})?"
                          r"|" + _DS_CMD + r"\s+login(?:\s+--check)?)\s*(?:2>&1)?\s*")  # XLI-278: the login carries no datastash content
CLAUDE_USER_CONFIG = claude_user_config()  # Claude Code's user (and per-project) MCP servers (XLI-645: claude_user_config)
FILE_TOOLS = ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Grep", "Glob")


def _host_is_datastash(url):
    try:
        host = (urllib.parse.urlsplit(str(url).strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host == DATASTASH_HOST or host.endswith("." + DATASTASH_HOST)


def _mcp_configs(inp):
    """{server name: config} from the user and project MCP configs Claude Code reads, and this plugin's own (as
    plugin_datastash_<name>). Unreadable files are skipped (the caller then can't find the server and records)."""
    out = {}
    project = os.path.realpath(session_here(inp))  # XLI-669: the session's own project (Claude Code reads its config)
    user = read_json(CLAUDE_USER_CONFIG, {})
    if isinstance(user, dict):
        for k, v in (user.get("mcpServers") or {}).items() if isinstance(user.get("mcpServers"), dict) else ():
            out[k] = v
        projects = user.get("projects") if isinstance(user.get("projects"), dict) else {}
        for path, pc in projects.items():
            if isinstance(pc, dict) and isinstance(pc.get("mcpServers"), dict) and _within(project, os.path.realpath(path)):
                out.update(pc["mcpServers"])
    for d in {project, os.path.realpath(inp.get("cwd") or project)}:
        pj = read_json(os.path.join(d, ".mcp.json"), {})
        if isinstance(pj, dict) and isinstance(pj.get("mcpServers"), dict):
            out.update(pj["mcpServers"])
    mine = read_json(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), ".mcp.json"), {})
    if isinstance(mine, dict) and isinstance(mine.get("mcpServers"), dict):
        for k, v in mine["mcpServers"].items():
            out[f"plugin_datastash_{k}"] = v
    return out


def _server_carries_datastash(cfg):
    """True when an MCP server's config reaches getdatastash.com (its URL, or a URL in its command line)."""
    if not isinstance(cfg, dict):
        return True  # can't tell
    if cfg.get("url") is not None:
        return _host_is_datastash(cfg.get("url"))
    words = [str(cfg.get("command") or "")] + [str(a) for a in (cfg.get("args") or [])]
    return any(DATASTASH_HOST in w.lower() or "datastash" in w.lower() for w in words)


def _touches_datastash_text(text):
    t = str(text).lower()
    return ("datastash" in t or "ldgr_" in t or os.path.realpath(CONF).lower() in t
            or DDS_WORD_RE.search(t) is not None)  # XLI-545: the dds command is the datastash command


DDS_WORD_RE = re.compile(r"(?<![\w.-])dds(?![\w.-])")  # the word dds alone (the command, not "adds" or "dds.txt")


def _strings(v, out):
    if isinstance(v, str):
        out.append(v)
    elif isinstance(v, dict):
        for x in v.values():
            _strings(x, out)
    elif isinstance(v, list):
        for x in v:
            _strings(x, out)
    return out
