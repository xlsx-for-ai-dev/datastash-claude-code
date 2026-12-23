# `datastash sync you@email.com` (datastash emails a 6-digit code), then `datastash sync 482913` in the same session:
# this computer (this OS login, every folder under it) is signed in, this folder's agent is registered on that login,
# picks up its key and answer key, gets its notes tab, and the plugin says "Done." Both typed lines pass the person-typed
# check (the checker acts only once the transcript shows them typed by the person). A code signs in only the computer
# that asked (x-live: the batch listing is off): no waiting requests at session start, no batching. On such a login,
# /datastash:install and /datastash:uninstall run on the login's REST routes, by the plugin, with no connector.
EMAIL_WAIT_PATH = "/api/v1/device/email/wait"
EMAIL_START_PATH = "/api/v1/device/email/start"
EMAIL_CODE_PATH = "/api/v1/device/email/code"
AGENTS_LIST_PATH = "/api/v1/agent/agents"
AGENTS_NOTE_PATH = "/api/v1/agent/agents/note"
EMAIL_LOGIN_FILE = os.path.join(CONF, "login.email.json")  # {"at"}: this computer's login came from the emailed code
EMAIL_RE = r"[^\s@<>\"'`]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}"
SYNC_EMAIL_RE = re.compile(r"\s*" + SYNC_WORDS + r"\s+(" + EMAIL_RE + r")\s*", re.I)  # XLI-502
SYNC_CODE_RE = re.compile(r"\s*" + SYNC_WORDS + r"\s+(\d{6})\s*", re.I)  # XLI-502
# XLI-470: the install command with an email instead of a name: install, and sign in with that email (never a name)
INSTALL_EMAIL_RE = re.compile(r"\s*(?:/?datastash:install|(?:datastash|dds)\s+install)\s+(" + EMAIL_RE + r")\s*",
                              re.I)  # XLI-530: the same forms as INSTALL_RE
ALREADY_SIGNED_IN_LINE = "This computer is already signed in."
EXAMPLE_EMAILS = ("you@email.com",)  # XLI-470 (owner): the example address the plugin's own lines show: never signed in
EXAMPLE_EMAIL_LINE = "That's the example address. Type **dds sync** with your own email."
INSTALL_EMAIL_ONLY_LINE = "Type **dds install you@email.com** to install and sign in."  # any other argument
EMAIL_CODE_LIFE = 600  # the emailed code works for 10 minutes
LOGIN_STEP_KINDS = ("sync_email", "sync_code", "login_install", "login_uninstall", "fleet_create", "fleet_list",
                    "fleet_revoke", "computers_list", "computer_remove",  # XLI-419: the fleet-key and computers lines too
                    "install_email",  # XLI-470: the install command with an email: the email sign-in's first step
                    "login_sync",  # XLI-494: the typed datastash sync on an emailed-code login, done by the plugin
                    "uninstall_all", "agent_remove",  # XLI-511: the uninstall's typed yes; datastash remove NAME
                    "agent_move",  # XLI-1303b: datastash move NAME
                    "account_delete",  # XLI-987: dds delete my account EMAIL
                    "login_vis",  # XLI-577: make NAME private|public on the computer's sign-in
                    "dds_main", "dds_name", "dds_vis",  # XLI-579: dds main, dds name NAME, dds private|public
                    "mausbot_setup")  # XLI-660: the typed install on a live sign-in sets the MausBot bots up
LOGIN_STEP_WAIT = 25.0  # the Stop hook (30 s) waits this long at most for the plugin's own step to finish (XLI-427)
SIGN_IN_FIRST_LINE = "Type **dds sync you@email.com** on every machine you are using."
# XLI-508 (S45): before this computer signs in, Claude Code shows its own note that a server "needs authentication" (it is
# Claude Code's, not datastash's, so the plugin can't take it away). Every line that asks a not-signed-in person to sign
# in says once, plainly, to ignore it; it goes once the computer is signed in.
MCP_NOTE_LINE = "Ignore Claude Code's \"needs authentication\" note; datastash doesn't need it."


def with_mcp_note(line):
    return f"{line} {MCP_NOTE_LINE}" if line and MCP_NOTE_LINE not in line else line
CHECK_EMAIL_LINE = "Check your email for a 6-digit code. Then type just the code here."  # XLI-530 item 3
DONE_LINE = "Done."
NO_CODE_ASKED_LINE = ("Not done: no code was asked for on this computer in the last 10 minutes. Type **dds sync you@email.com** first.")
BAD_CODE_LINE = "Not done: that code is wrong or expired. Type **dds sync you@email.com** for a new one."
SIGN_IN_FAILED_LINE = "Not done: datastash could not be reached. Type **dds sync you@email.com** again in a minute."
