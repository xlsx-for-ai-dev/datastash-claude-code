# tools, the PostToolUse hook touches the agent's step row: POST /api/v1/agent/rows/touch (x-live #484) sets the row's
# last_seen (or the named column) to now on the row with that key, and only there; datastash never adds a row for a
# touch (no such row: 404, nothing written), and the plugin sends nothing else. At most once per STEP_TOUCH_SECONDS per
# folder and step, from a detached background run, so a tool call is never slowed. The step is named by
# `datastash heartbeat STEP [--tab TAB] [--column COLUMN]` in the folder (or DATASTASH_STEP / DATASTASH_STEP_TAB in the
# session's environment); `datastash heartbeat off` stops it. Never in the person's main session, an off or a private
# folder. With N1 (a deadline on a row) this makes "quiet for N minutes" mean no tool use for N minutes.
STEP_TOUCH_PATH = "/api/v1/agent/rows/touch"
STEP_CONF = os.path.join(CONF, "heartbeat.json")  # {"projects": {folder: {"key", "tab", "column", "at"}}}
STEP_TOUCH_SECONDS = 60.0
STEP_TAB_DEFAULT = "Card steps"
STEP_USAGE = ("usage: datastash heartbeat [STEP [--tab TAB] [--column COLUMN] | off]   (touch STEP's row in TAB, default "
              f'"{STEP_TAB_DEFAULT}", column last_seen, while this folder\'s agent uses tools)')
STEP_NAME_RE = re.compile(r"[^\x00-\x1f\x7f]{1,200}")


def _step_settings():
    s = read_json(STEP_CONF, {})
    return s if isinstance(s.get("projects"), dict) else {"projects": {}}


def step_for(folder):
    """{"key", "tab", "column"} for this folder's heartbeat, or None. DATASTASH_STEP (and DATASTASH_STEP_TAB) win."""
    env = os.environ.get("DATASTASH_STEP", "").strip()
    if env:
        st = {"key": env, "tab": os.environ.get("DATASTASH_STEP_TAB", "").strip() or STEP_TAB_DEFAULT, "column": "last_seen"}
    else:
        st = _step_settings()["projects"].get(os.path.realpath(folder))
    if not isinstance(st, dict) or not all(isinstance(st.get(k), str) and STEP_NAME_RE.fullmatch(st[k])
                                           for k in ("key", "tab", "column")):
        return None
    return {k: st[k] for k in ("key", "tab", "column")}
