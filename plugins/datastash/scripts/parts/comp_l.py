# the agent's own status line (own_status_set_call) is answered "allow" and never waits for a permission dialog.
# XLI-701 (owner 12-05): kept, unchanged, when the old main-session setting was removed.
_CLEAN_DS = r'(?:datastash|dds|(?:python3 )?"\$\{CLAUDE_PLUGIN_ROOT\}/(?:bin|scripts)/datastash")'  # on PATH, or the plugin's
_CLEAN_DS_PREFIX = re.compile(_CLEAN_DS + r"(?= |$)")
_CLEAN_BARE = r"[A-Za-z0-9_./:=,@%+~^-]"  # no shell meaning at all: no glob (* ? [ ]), brace ({ }), quote, $, `, \, #,
# !, ;, &, |, <, > or ( ): review 2, a glob is expanded after the check (cat /pro?/self/environ), so none is let through
_CLEAN_WORD = re.compile(r"(?:" + _CLEAN_BARE + r"+|'[^']*'|\"(?:" + _CLEAN_BARE + r"| )*\")+")
_CLEAN_PIECE = re.compile(_CLEAN_BARE + r"+|'([^']*)'|\"([^\"]*)\"")


def _clean_words(cmd):
    """The words of a command made only of plain words and quoted literals, unquoted; None for anything else. Bash
    gives every allowed character its literal meaning (single quotes keep everything literal, double quotes here hold
    no $, `, \\ or "; no unquoted glob or brace), so the words are exactly what the program gets."""
    words, pos = [], 0
    while True:
        while cmd.startswith(" ", pos):
            pos += 1  # runs of spaces between words
        if pos >= len(cmd):
            return words
        m = _CLEAN_WORD.match(cmd, pos)
        if m is None or (m.end() < len(cmd) and cmd[m.end()] != " "):
            return None
        part, pos = m.group(0), m.end()
        words.append("".join(m.group(1) if m.group(1) is not None else m.group(2) if m.group(2) is not None
                             else m.group(0) for m in _CLEAN_PIECE.finditer(part)))


_CLEAN_AGENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


def _clean_ds_words(cmd):
    """The datastash command's own words, after an optional `--agent NAME`, or None: the command on PATH, the plugin's
    one "${CLAUDE_PLUGIN_ROOT}" spelling, or this script by its path; plain words and quoted literals only."""
    m = _CLEAN_DS_PREFIX.match(cmd)
    if m:
        rest = cmd[m.end():]
        if any(c in rest for c in "#`$\\!"):
            return None
        words = _clean_words(rest)
    else:
        if any(c in cmd for c in "#`$\\!"):
            return None
        words = _clean_words(cmd)
        if not words:
            return None
        ds = words[1:] if words[0] == "python3" else words
        if not (ds and ds[0].startswith("/") and os.path.realpath(ds[0]) == os.path.realpath(__file__)):
            return None
        words = ds[1:]
    if words is None:
        return None
    if words[:1] == ["--agent"]:
        return words[2:] if len(words) > 1 and _CLEAN_AGENT_NAME.fullmatch(words[1]) else None
    if words and words[0].startswith("--agent"):
        name = words[0][len("--agent="):] if words[0].startswith("--agent=") else ""
        return words[1:] if _CLEAN_AGENT_NAME.fullmatch(name) else None
    return words


def _ds_own_files():
    """1.0.89 review: the real paths of this copy's own command: this script and its PATH launcher (scripts/cli).
    XLI-545: and the fixed launcher (datastash and dds) in the plugin's own folder, which runs this plugin's copy."""
    me = os.path.realpath(__file__)
    return {me, os.path.realpath(os.path.join(os.path.dirname(me), "cli", "datastash"))} | fixed_command_files()
