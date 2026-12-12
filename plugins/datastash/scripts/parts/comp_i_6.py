# 1.0.16: the final result, for the model to relay verbatim as its whole reply (the person sees plain text, not only a
# collapsed hook note).
RELAY_AI = (f"{CMD_NOTE}: the plugin's final result. Make no more datastash calls. Your whole reply is exactly the text "
            "between the two lines below, word for word, with nothing before or after it: no step narration, no summary, "
            "no \"the plugin says\".\n----\n{text}\n----")
# XLI-434: in the desktop app's Code tab (and any session with many tools) the connector's tools are deferred: listed by
# name only until ToolSearch loads them. The install once said "not connected" when they were only deferred.
CONNECTOR_PREFIX = "mcp__plugin_datastash_datastash__"


def load_tools_ai(*tools):
    """The step that loads the connector's deferred tools (named in full) before anything decides they are missing."""
    return ("If the datastash connector's tools are not in your tool list yet, load them first with ToolSearch, query "
            "\"select:" + ",".join(CONNECTOR_PREFIX + t for t in tools) + "\"; the connector is missing only when "
            "ToolSearch finds none of them.")


LOAD_TOOLS_AI = load_tools_ai("ledger_agents_list", "ledger_agents_note")
INSTALL_AI = (f"{CMD_NOTE}: the person typed the datastash install command. {{load}} In this turn make exactly "
              "these datastash connector calls, in order, and nothing else: {steps}ledger_agents_list; then "
              f'ledger_agents_note with kind "install". {_SAY} If no datastash connector tool is there even after '
              f'ToolSearch, tell the person exactly: "{NO_CONNECTOR_LINE}"')
INSTALL_KEY_STEPS = ('ledger_agent_register with name "{name}"; then ledger_agent_key with that name, the agent_id it '
                     "answered and only_if_no_key true; then ")
UNINSTALL_LIST_AI = (f"{CMD_NOTE}: the person typed the datastash uninstall command. {LOAD_TOOLS_AI} Call the "
                     "datastash connector's "
                     f"ledger_agents_list once, then stop and wait for the person's answer. {_SAY}")
UNINSTALL_NOTE_AI = (f"{CMD_NOTE}: the person picked datastash agents to remove. {{list}}Call the datastash connector's "
                     f'ledger_agents_note once with kind "uninstall". {_SAY}')
PICK_REFUSED_AI = (f"{CMD_NOTE}: the plugin refused the person's names and removed nothing; it showed them the reason. "
                   "Make no more datastash calls. Say only: \"Nothing was removed.\" Never say an agent is listed, ready, "
                   "picked or about to be removed, and never say datastash did or did not run a step.")
VIS_AI = (f'{CMD_NOTE}: the person typed "make <name> {{kind}}" (one of their datastash agents\' private or public). '
          + LOAD_TOOLS_AI + " Call the datastash connector's ledger_agents_list once, then stop: the plugin says the next "
          "step. " + _SAY)
VIS_NOTE_AI = (f"{CMD_NOTE}: the person's agent is on the list. Call the datastash connector's ledger_agents_note once "
               f'with kind "{{kind}}". {_SAY}')
VIS_NOT_AGENT_AI = (f"{CMD_NOTE}: none of the person's datastash agents has that name, so datastash changed nothing. "
                    "Make no more datastash calls for it; if the prompt meant something else (code, say), do that the "
                    "ordinary way.")
VIS_PICK_LINE = ("Not done: a name you typed matches two of your agents, or is not on your list. Nothing changed. Type "
                 "the name as /datastash:uninstall lists it.")
VIS_REFUSED_LINE = ("Not done: {why}. Nothing was changed. Type the names exactly as /datastash:uninstall lists them, "
                    "separated by commas or spaces.")
VIS_REFUSED_AI = (f"{CMD_NOTE}: the plugin refused the person's names and changed nothing; it showed them the reason. "
                  "Make no more datastash calls. Say only: \"Nothing was changed.\" Never say an agent is listed, ready, "
                  "picked or about to change, and never say datastash did or did not run a step.")
VIS_BRAKED_LINE = "Not done: too many changes just now. Wait a few minutes, then try again."
NOTE_INSTALL_AI = (f"{CMD_NOTE}: the person installed datastash for all their agents. Call the datastash connector's "
                   'ledger_agent_key now with name "{name}", agent_id "{agent_id}" and only_if_no_key true. ' + _SAY)

# Every file and keychain item the plugin ever writes, in one table. Per agent ({s}: its local slug, never a server
# name): exactly these. The box (when its last agent goes): these, every per-agent row, and the whole config folder.
AGENT_FILES = (
    "{c}/agent-{s}.key", "{c}/agent-{s}.json", "{c}/agent-{s}.proof", "{c}/agent-{s}.pending.proof",
    "{c}/agent-{s}.answer", "{st}/agent-{s}.json",
    "{st}/agent-{s}.listener.lock", "{st}/agent-{s}.state.lock", "{st}/agent-{s}.mint.lock", "{st}/agent-{s}.log",
    "{st}/agent-{s}.log.1",
    "{p}/agent-{s}.verifier", "{st}/status-sent-{s}.json", "{st}/status-written-{s}", "{st}/status-out-{s}.json",
    "{st}/status-snap-{s}.json", "{st}/status-reminded-{s}", "{st}/agent-{s}.chatkey",
    "{st}/outbox-{s}.add.lock", "{st}/outbox-{s}.send.lock", "{st}/outbox-{s}.refused.json",
    "{st}/jobs-{s}.json", "{st}/jobs-{s}.json.lock", "{st}/jobs-{s}.paths.json",  # XLI-514: its local jobs files
    "{st}/filemap-private-{s}.json")  # XLI-932b2: its private file map (paths of folders with no remote)
# (1.0.83's jobs-paths-{s}.json is first moved to jobs-{s}.paths.json by _jobs_old_paths_move, only when it is shaped as a
# paths file; so "datastash remove paths-X" never takes agent X's paths file, and "remove X" never paths-X's jobs file.)
# Plus its offline outbox folder (XLI-408): {st}/outbox-{s}/ with its kept writes (<16 digits>.json) and next.json (_drop_outbox).
# Plus each session's standby lock for the agent (XLI-374): {st}/agent-{s}.standby-<16 hex>.listener.lock (standby_path).
AGENT_STANDBY_RE = r"agent-{s}\.standby-[0-9a-f]{{16}}\.listener\.lock"
AGENT_KEYCHAIN = (AGENT_ANSWER_ACCOUNT + "{s}",)
BOX_FILES = ("{m}/" + MAIN_MARKER,)  # outside the config folder: only the main folder's marker
BOX_KEYCHAIN = (KEYCHAIN_ACCOUNT, ANSWER_KEY_ACCOUNT, PENDING_SIGNOUT_ACCOUNT)  # the login's refresh token and answer key; XLI-530: sign-outs still to do
BOX_DIRS = ("{c}",)  # the plugin's own folder, whole: every file README's table lists (login, state/, pending/, off/, ...)


def _fill(t, s=""):
    return t.format(c=CONF, st=STATE, p=PENDING, m=MAIN_DIR, s=s)
