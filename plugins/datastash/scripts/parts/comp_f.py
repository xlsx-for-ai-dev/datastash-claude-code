# `datastash fleet-key create <name> [--expires <time>]`: the plugin checks it was typed by the person (the checker), signs
# the typed proof with this computer's login answer key (bound to the name and the expiry) and shows the key ONCE, to the
# person only (the Stop hook's line, never the model). A machine holding the key (DATASTASH_FLEET_KEY, or the mode-600 file
# ~/.config/datastash/fleet.key) joins by itself at session start: its OWN computer login, with no typing and no email,
# and then this folder's agent is set up on that login the normal way (in the background). `datastash fleet-key list` and
# `datastash fleet-key revoke <name>` (typed by the person too) show and stop keys; a revoke signs every machine out.
FLEET_CREATE_PATH = "/api/v1/device/fleet-key/create"
FLEET_JOIN_PATH = "/api/v1/device/fleet-key/join"
FLEET_LIST_PATH = "/api/v1/device/fleet-keys"
FLEET_REVOKE_PATH = "/api/v1/device/fleet-key/revoke"
FLEET_KEY_FILE = os.path.join(CONF, "fleet.key")
# XLI-697: the typed create saves the key, never shown: here, and as the outgoing copy an agent carries by name to the
# other logins' incoming spot (both outside the config folder). The made-here marker (a hash only) holds this computer
# from joining with its own key until `datastash fleet-key hold-off`.
FLEET_MADE_FILE = os.path.join(STATE, "fleet-made.json")
FLEET_IMPORTED_FILE = os.path.join(STATE, "fleet-imported.json")  # {"k": hash}: the key here came in through the incoming spot
FLEET_STAGE_DIRS = (".datastash-outgoing", ".datastash-incoming")
FLEET_OUT_FILE = os.path.join(HOME, FLEET_STAGE_DIRS[0], "fleet.key")
FLEET_IN_FILE = os.path.join(HOME, FLEET_STAGE_DIRS[1], "fleet.key")
FLEET_LOGIN_FILE = os.path.join(CONF, "login.fleet.json")  # {"fleet", "at"}: this computer's login joined with a fleet key
FLEET_KEY_RE = r"dsfk_[A-Za-z0-9_\-]{43}"
FLEET_NAME_RE = r"[a-z0-9][a-z0-9-]{0,39}"
FLEET_ACTION = "fleet_key_create"
FLEET_STEP_KINDS = ("fleet_create", "fleet_list", "fleet_revoke")
FLEET_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+fleet-key\s+(create|list|revoke)(?:\s+(.*?))?\s*", re.I | re.S)
FLEET_EXPIRES_RE = re.compile(r"(\d{1,5})\s*(m|min|mins|minutes?|h|hours?|d|days?|w|weeks?)", re.I)
FLEET_UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}
FLEET_USAGE_LINE = ("Not done. Type **dds fleet-key create NAME** (optional **--expires 1d**), "
                    "**dds fleet-key list** or **dds fleet-key revoke NAME**. A name is lower-case letters, "
                    "digits or dashes.")
FLEET_NO_LOGIN_LINE = "Not done: this computer is not signed in. Type **dds sync you@email.com** first."
FLEET_NO_AGENT_LINE = "Not done: this computer has no datastash agent to sign with yet. Type **/datastash:install** first."
FLEET_FAILED_LINE = "Not done: datastash could not be reached. Try again in a minute."
FLEET_SAVED_LINE = "Fleet key saved on this computer."
FLEET_FILE_THERE_LINE = "Not done: a fleet key is already on this computer. Nothing was made."
FLEET_SAVE_FAILED_LINE = ("Not done: the fleet key could not be saved on this computer. Type **dds fleet-key revoke "
                          "{name}**.")
FLEET_HOLD_OFF_LINE = "Hold lifted: this computer joins at its next session start."
FLEET_FORGET_LINE = "Fleet key removed from this computer."
FLEET_SELF_SAVED_LINE = "Box key {name} saved on this computer (never shown). It signs this computer back in if datastash ends its sign-in by itself."
FLEET_SELF_THERE_LINE = "This computer already has a box key."
FLEET_JOINED_LINE = "This machine joined the fleet **{fleet}** and is signed in to datastash."
FLEET_REFUSED_LINE = ("This machine's fleet key did not sign it in (wrong, revoked or expired). Ask for a new one, or "
                      "type **dds sync you@email.com**.")
FLEET_FILE_OPEN_LINE = ("The fleet key file ~/.config/datastash/fleet.key can be read by others, so it was not used. "
                        "Run: chmod 600 ~/.config/datastash/fleet.key")


def fleet_expires_of(text):
    """Seconds for an --expires value (30m, 12h, 1d, 2w), else None; 'bad' for anything else."""
    m = FLEET_EXPIRES_RE.fullmatch(text.strip()) if isinstance(text, str) else None
    if not m:
        return "bad"
    n = int(m.group(1)) * FLEET_UNITS[m.group(2)[0].lower()]
    return n if 60 <= n <= 10 * 365 * 86400 else "bad"


def fleet_prompt_of(text):
    """The person's whole prompt `datastash fleet-key ...`: ("create", name, seconds|None), ("list",), ("revoke", name),
    "usage" for a malformed one, else None (any other prompt)."""
    m = FLEET_PROMPT_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 200 else None
    if not m:
        return None
    verb, rest = m.group(1).lower(), (m.group(2) or "").strip()
    if verb == "list":
        return ("list",) if not rest else "usage"
    parts = rest.split()
    if not parts or not re.fullmatch(FLEET_NAME_RE, parts[0]):
        return "usage"
    if verb == "revoke":
        return ("revoke", parts[0]) if len(parts) == 1 else "usage"
    exp = None
    if len(parts) > 1:
        tail = " ".join(parts[1:])
        em = re.fullmatch(r"--expires(?:=|\s+)(.+)", tail)
        exp = fleet_expires_of(em.group(1)) if em else "bad"
        if exp == "bad":
            return "usage"
    return ("create", parts[0], exp)


def fleet_action(name, seconds):
    return f"{FLEET_ACTION}:{name}:{seconds or 0}"
