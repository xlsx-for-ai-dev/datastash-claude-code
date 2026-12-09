FEED_TAB = {"github": ("PRs and CI", "owner/repo #123"), "linear": ("Cards", "XLI-12"), "jira": ("Issues", "PROJ-7")}
_GH_LOOKUPS = {"pr": ("view", "list", "checks", "status"), "run": ("list", "view", "watch")}
# XLI-323: the second word kept for these tools, from this fixed list only. Any other word in that place (a team,
# project, org, host or other name) is never kept and the command is not counted.
LOOKUP_SUBCOMMANDS = {
    "linear": ("issue", "issues", "team", "teams", "project", "projects", "cycle", "cycles", "milestone", "label",
               "labels", "document", "documents", "initiative", "user", "users", "me"),
    "jira": ("issue", "epic", "sprint", "board", "project", "release", "me"),
    "sentry-cli": ("issues", "events", "releases", "projects", "organizations", "deploys", "monitors", "repos",
                   "info"),
}
_SEG_RE = re.compile(r"&&|\|\||[;|&\n()`]")
HOOK_ID_RE = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
LOOKUP_DO_NOTE = ("{note}: the person typed \"do {n}\": yes to datastash keeping {topic} ready. The plugin checks it was "
                  "typed by them, then sets up the {label} feed with the agent key of \"{who}\". Run `datastash lookups "
                  "steps {svc}` now (it waits for that setup) and follow the steps it prints; tell the person, in plain "
                  "words, anything they must do once. Never run a fetch or set_secret line: the plugin hands secrets in "
                  "itself.")


_GH_API_VALUE_SHORT = "HXfFpqt"  # gh api's short flags that take a value (-H header, -X method, -f/-F field, ...)


def gh_api_writes(args):
    """True when `gh api` args send a write: -X/--method other than GET, or a body (-f, -F, --field, --raw-field,
    --input), combined short forms (-XPOST, -iXPOST, -Ftitle=x) and --flag=value forms included."""
    i = 0
    while i < len(args):
        w = args[i]
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if w == "--":
            return False
        if w.startswith("--"):
            flag, eq, val = w.partition("=")
            if flag in ("--field", "--raw-field", "--input"):
                return True
            if flag == "--method":
                if (val if eq else nxt).upper() != "GET":
                    return True
                i += 0 if eq else 1
        elif w.startswith("-") and len(w) > 1:
            for k, c in enumerate(w[1:], start=1):
                if c in "fF":
                    return True
                if c in _GH_API_VALUE_SHORT:
                    rest = w[k + 1:]
                    if c == "X" and (rest or nxt).upper() != "GET":
                        return True
                    if not rest:
                        i += 1  # the value is the next word
                    break
        i += 1
    return False


def lookup_shape(cmd):
    """(service, shape) for a shell command that looks something up in an outside tool, else None. The shape is the
    tool and its subcommand only ("gh pr view", "gh api pulls", "linear issue"), every word from a fixed list: no
    argument or name is ever kept."""
    if not isinstance(cmd, str) or len(cmd) > 100000:
        return None
    for seg in _SEG_RE.split(cmd):
        try:
            words = shlex.split(seg)
        except ValueError:
            continue
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0], re.S):
            words.pop(0)  # VAR=value prefixes (a token, say) are skipped, never kept
        if len(words) < 2:
            continue
        tool = os.path.basename(words[0])
        service = LOOKUP_TOOLS.get(tool)
        if service is None:
            continue
        if tool == "gh":
            if words[1] in _GH_LOOKUPS and len(words) > 2 and words[2] in _GH_LOOKUPS[words[1]]:
                return service, f"gh {words[1]} {words[2]}"
            if words[1] == "api":
                if gh_api_writes(words[2:]):
                    continue  # XLI-328 (P6): a write is never a lookup
                paths = [w for w in words[2:] if not w.startswith("-")]
                for part in ("pulls", "actions"):
                    if any(re.search(rf"(^|/){part}(/|\?|$)", w) for w in paths):
                        return service, f"gh api {part}"
            continue
        if words[1] in LOOKUP_SUBCOMMANDS.get(tool, ()):
            return service, f"{tool} {words[1]}"
    return None
