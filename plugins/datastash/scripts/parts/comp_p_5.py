# Claude Code's own marketplace auto-update is off for a third-party marketplace like ours, and only the person (/plugin,
# Marketplaces) or an admin's managed settings can turn it on; marketplace.json has no field for it. So the plugin asks
# Claude Code itself: at most once an hour (XLI-452), in the background at session start, when the plugin repo has a release tag
# (vX.Y.Z; never a branch head) newer than this copy, it runs `claude plugin marketplace update datastash`, checks that
# the refreshed catalog pins exactly that tag's commit, and only then `claude plugin update datastash@datastash`. No file
# of Claude Code's or of the plugin is written by hand; no person step. The new version loads at the next start, which
# says UPDATED_LINE once. Failures are logged, never shown, never a block.
RELEASE_REPO = "https://github.com/xlsx-for-ai-dev/datastash-claude-code.git"
MARKETPLACE_NAME = "datastash"
PLUGIN_ID = "datastash@datastash"
SELF_UPDATE_EVERY = 3600  # XLI-452: at most once an hour (was once a day); one git ls-remote per check
SELF_UPDATE_STALE = 15 * 60  # XLI-429: an unfinished check ("checking") is tried again after this
SELF_UPDATE_FILE = os.path.join(STATE, "self-update.json")  # last check time and result (no secret)
# XLI-521 (1.0.92): the hour no longer holds a session start back. A real session start checks unless a check FINISHED in
# the last 5 minutes (whoever ran it: doctor, another session); a running listener and the person's typed prompt check
# once no check finished in the last hour; a pin-mismatch (the catalog lags the tag) is tried again after 15 minutes.
SELF_UPDATE_START_GAP = 5 * 60
SELF_UPDATE_PIN_RETRY = 15 * 60
SELF_UPDATE_TRIGGERS = ("start", "compact", "listener", "prompt", "doctor", "install", "now", "hour")
# One plain line per check (time, trigger, this copy, newest release, result), readable with any text viewer; kept small
# by trimming its oldest lines (never another file).
SELF_UPDATE_LOG = os.path.join(STATE, "self-update.log")
SELF_UPDATE_LOG_MAX_BYTES = 48 * 1024
SELF_UPDATE_LOG_KEEP = 300
VERSION_SEEN_FILE = os.path.join(STATE, "version-seen.json")  # the version the last session start ran
UPDATED_LINE = "datastash updated to v{version}"
RELEASE_TAG_RE = re.compile(r"([0-9a-f]{40})\trefs/tags/v(\d{1,4}\.\d{1,4}\.\d{1,4})(\^\{\})?")
CLAUDE_RUN_SECONDS = 300


def newest_release(ls_remote):
    """(version, commit) of the newest vX.Y.Z tag in `git ls-remote --tags` output, the commit peeled for an annotated
    tag; None when there is none. Branch heads and any other ref never count."""
    tags = {}
    for line in (ls_remote or "").splitlines():
        m = RELEASE_TAG_RE.fullmatch(line.strip())
        if m:
            sha, v, peeled = m.groups()
            if peeled or v not in tags:
                tags[v] = sha
    if not tags:
        return None
    v = max(tags, key=version_tuple)
    return v, tags[v]


def catalog_pin(catalog):
    """(ref, sha) the marketplace catalog's datastash entry is pinned to, or None (a relative path, a moving branch)."""
    try:
        entry = next(p for p in catalog["plugins"] if p.get("name") == "datastash")
        src = entry["source"]
        sha, ref = src.get("sha"), src.get("ref")
    except (KeyError, TypeError, AttributeError, StopIteration):
        return None
    if src.get("source") not in ("git-subdir", "github", "url") or not re.fullmatch(r"[0-9a-f]{40}", str(sha)):
        return None
    return ref, sha


def installed_from_marketplace(root=None):
    """True for a copy Claude Code installed from the datastash marketplace (its cache folder); a --plugin-dir or local
    development copy never updates itself."""
    root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
    return root.split(os.sep)[-4:-1] == ["cache", MARKETPLACE_NAME, "datastash"]  # <plugins>/cache/<market>/<plugin>/<v>


def marketplace_catalog(root=None):
    """Claude Code's own copy of the datastash catalog (read only), or None. Its plugins folder is the one this copy was
    installed in (<plugins>/cache/datastash/datastash/<version>)."""
    root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
    plugins = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(root))))
    known = read_json(os.path.join(plugins, "known_marketplaces.json"), {}).get(MARKETPLACE_NAME)
    where = known.get("installLocation") if isinstance(known, dict) else None
    where = where if isinstance(where, str) and where else os.path.join(plugins, "marketplaces", MARKETPLACE_NAME)
    return read_json(os.path.join(where, ".claude-plugin", "marketplace.json"), None)


def _ls_remote(repo=RELEASE_REPO):
    """The release repo's tags (`git ls-remote --tags`), or None. Never prompts (no terminal, no askpass)."""
    if os.environ.get("DATASTASH_NO_NETWORK") == "1" and "://" in repo:
        return None
    git = shutil.which("git")
    if not git:
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", SSH_ASKPASS="")
    try:
        r = subprocess.run([git, "ls-remote", "--tags", repo], capture_output=True, text=True, timeout=60, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _run_claude(args, cwd=None, env=None, timeout=CLAUDE_RUN_SECONDS):
    """Claude Code's own plugin command (in folder cwd, XLI-475: a project scope's own folder); its exit code (127 when
    there is no `claude` on PATH). XLI-997: env and timeout for a MausBot account's own run."""
    claude = shutil.which("claude")
    if not claude:
        return 127
    try:
        return subprocess.run([claude] + args, capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, cwd=cwd, env=env).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


# The person's own off switch (review 1, owner 11-23): Claude Code keeps its own auto-update toggle for the person, so the
# plugin's self-update has one too. On from the start; the person's typed "turn off self-update" / "turn on self-update"
# is saved by the plugin (like the other setting phrases), kept with the other per-person settings on this computer.
SELF_UPDATE_NOTE = "datastash note (self-update; the person's own choice)"
SELF_UPDATE_PHRASES = (
    ("off", re.compile(r"turn off ((?:datastash|dds) )?self[- ]?updates?|((?:datastash|dds) )?self[- ]?updates? off")),
    ("on", re.compile(r"turn on ((?:datastash|dds) )?self[- ]?updates?|((?:datastash|dds) )?self[- ]?updates? on")),
)
SELF_UPDATE_OFF_SAY = ('Self-update is off: datastash no longer updates itself on this computer. Type "turn on '
                       'self-update" to turn it back on.')
SELF_UPDATE_ON_SAY = ('Self-update is on: datastash checks for a reviewed release at most once an hour and updates itself. Type '
                      '"turn off self-update" to stop it.')


def self_update_on():
    """The person's self-update choice on this computer: True (the default) unless they typed it off."""
    v = read_json(CONSENT_PATH, {})
    v = v.get("self_update") if isinstance(v, dict) else None
    return not (isinstance(v, dict) and v.get("on") is False)


def set_self_update(on):
    """Save the choice; every other per-person setting stays."""
    whole = read_json(CONSENT_PATH, {})
    whole = whole if isinstance(whole, dict) else {}
    whole["self_update"] = {"on": bool(on), "at": int(time.time())}
    ensure_dirs()
    write_private(CONSENT_PATH, json.dumps(whole))
    return bool(on)


def self_update_phrase(text):
    """"off", "on" or None: only the person's whole short prompt counts."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    t = _phrase(text)
    return next((k for k, r in SELF_UPDATE_PHRASES if r.fullmatch(t)), None)


def self_update_prompt_context(inp):
    """The UserPromptSubmit note for the person's typed self-update phrase (saved here), or None for any other prompt.
    The agent confirms in one line."""
    kind = self_update_phrase(inp.get("prompt") if isinstance(inp, dict) else None)
    shape = hook_shape(inp) if kind is not None else None
    if shape is None:
        return None
    # XLI-489: on and off are the person's own typed line, saved by the checker (off stops every reviewed update)
    if not start_check(shape, "self_update_" + kind, inp.get("prompt"), {}):
        return None
    return setting_check_ai(SELF_UPDATE_NOTE, f"turn self-update {kind}")
