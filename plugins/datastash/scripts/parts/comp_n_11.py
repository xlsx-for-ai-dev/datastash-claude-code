# The person's chatstash setting (on or off, who set it and when) reaches every agent session as a datastash note, the
# trusted channel, never as a line in a tool result: at session start (always) and from the background listener when it
# changes. The setting and this chat's chat_key come from GET /api/v1/agent/chatstash on the agent's own key. The plugin
# holds the chat_key (state/agent-<name>.chatkey, mode 600, per session) and adds it to the connector's chat_save calls
# itself; the model never sees it (the hook takes it out of datastash answers), so saving needs nobody to ask for it.
CHATSTASH_PATH = "/api/v1/agent/chatstash"  # {chatstash: {state, set_by, set_at}, chat_key}; ?chat_key= keeps one
CHATSTASH_NOTE = "datastash note (chatstash; the person's own setting)"
CHATSTASH_ON = (CHATSTASH_NOTE + ": chatstash is on for this account ({who}). The datastash plugin saves each exchange "
                "of this chat itself after your reply: never call chat_save for it, never write a \"Saved\" line, and "
                "always give the person your full answer in your reply.")
CHATSTASH_OFF = (CHATSTASH_NOTE + ": chatstash is off for this account ({who}). Save this chat's exchanges only when "
                 "the person asks.")
CHATSTASH_WHO = "set by {by} at {at}"
CHATSTASH_WHO_BY = "set by {by}; when is not recorded"
CHATSTASH_WHO_AT = "set at {at}; who set it is not recorded"
CHATSTASH_WHO_NONE = "who set it and when is not recorded"
CHATSTASH_EVERY = 60  # the listener reads the setting at most this often
CHATSTASH_FIRST = 20  # and first this long after it starts (the session start has just said it)
CHAT_KEY_RE = r"[A-Za-z0-9._:\-]{1,100}"  # the server's own chat_key shape
CHAT_KEY_HIDDEN = "(this chat's key, held by the datastash plugin)"
# A failed call's text can't be rewritten (Claude Code's PostToolUseFailure output takes additionalContext only), so a
# held chat_key that shows up there is retired: the plugin reads a new one for the next chat_save and never sends the
# shown one again.
CHAT_KEY_RETIRED = ("datastash note (chatstash): that failed datastash call's text showed this chat's key. The plugin "
                    "retired it and adds a new one to the next chat_save itself; never send, keep or repeat a chat_key.")
CHAT_SAVE_RE = re.compile(r"mcp__(.+?)__chat_save")
CHATS_KEEP = 50  # sessions remembered per agent
_WHEN_RE = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(Z|[+-]00:?00)?")


def chatkey_path(s):
    return _fill("{st}/agent-{s}.chatkey", s)
