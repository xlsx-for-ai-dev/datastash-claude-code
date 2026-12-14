# On a real session the model put its whole answer only into chat_save's ai_reply, so the person saw just "Saved". Now
# the plugin saves each exchange itself, after the reply is shown: the Stop hook (and, as a fallback, the next prompt)
# starts one short background job that reads this session's own transcript and takes only the person's last typed
# message and the assistant's last visible text after it (no tool calls, tool outputs, file contents or thinking). It
# saves them with the connector's own chat_save (POST /mcp, tools/call, on the agent's key), keyed by this chat's
# chat_key and a turn number the plugin gives each typed message once, so a retry or a second hook saves it once. While
# datastash can't be reached the save waits in the offline outbox and goes out once. Only while session saving is on
# from this computer ("datastash sync" turned it on; "do not save my sessions" turns it off) and the account's setting
# is not off. The model no longer calls chat_save for these chats (its call is refused with one line while the plugin
# saves), and the person is told once per session, in the plugin's own line, that the session is being saved.
CHAT_SAVE_TOOL = "chat_save"
CHAT_AUTO_LINE = 'datastash: this session is being saved to your Chats tab. To stop, type "do not save my sessions".'
CHAT_SAVE_BY_PLUGIN = ("Not needed: the datastash plugin saves this chat's exchanges itself after each reply. Give the "
                       "person your full answer in your reply and don't mention saving.")
CHAT_AUTO_WAIT = 1.5  # seconds the background job waits for Claude Code to finish writing the turn
CHAT_AUTO_READ = 64 * 1024 * 1024  # how much of the transcript's end is read for the last exchange (a read window)
CHAT_AUTO_KEEP = 200  # typed messages whose turn numbers are remembered per session
_NOT_CHAT_RE = re.compile(r"\s*<(command-(message|name|args)|local-command-[a-z]+|bash-(input|stdout|stderr)|"
                          r"task-notification|system-reminder|user-prompt-submit-hook)\b")


def last_exchange(tp, bot=False):
    """(prompt id, the person's last typed message, the assistant's last visible text after it) from a transcript, or
    None when the turn has no visible text after the typed message (EPM 11-25: then nothing is saved and the exchange is
    not marked answered). The visible text is the LAST run of assistant text blocks in the turn: text the turn shows
    after its last tool call, else the last text it showed before one. Tool calls and results, thinking, meta and
    side-chain entries are never read. bot (XLI-652 P4, a MausBot bot's folder): the typed message is bot_turn_text's,
    and None from it on the newest typed entry saves nothing."""
    entries = _jsonl_tail(tp, CHAT_AUTO_READ)
    at = typed = None
    for i in range(len(entries) - 1, -1, -1):
        t = _typed_text(entries[i])
        if bot and t is not None:
            t = bot_turn_text(t)
            if t is None:
                return None
        if t is not None and t.strip() and not _NOT_CHAT_RE.match(t):
            at, typed = i, t
            break
    if at is None:
        return None
    e = entries[at]
    pid = e.get("promptId") or e.get("uuid")
    if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-]{7,63}", pid):
        return None
    run, last, cut = [], [], False
    for v in entries[at + 1:]:
        if v.get("isSidechain") or v.get("isMeta"):
            continue
        msg = v.get("message") if isinstance(v.get("message"), dict) else {}
        c = msg.get("content")
        if v.get("type") == "user":
            if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
                cut = True  # a tool ran: later text starts a new run
            continue
        if v.get("type") != "assistant" or v.get("isApiErrorMessage"):
            continue
        for x in c if isinstance(c, list) else [{"type": "text", "text": c}] if isinstance(c, str) else []:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "tool_use":
                cut = True
            elif x.get("type") == "text" and isinstance(x.get("text"), str) and x["text"].strip():
                if cut:
                    run, cut = [], False
                run.append(x["text"].strip())
                last = run
    if not last:
        return None
    return pid, typed.strip(), "\n\n".join(last)


def _chat_folder_sess(inp):
    """XLI-621: this folder's agent on the computer's sign-in (as the status list reads it, XLI-613), with this session's
    id, or None."""
    return _folder_status_sess(project_of(inp), this_session(inp))


def _chat_own(inp):
    """XLI-621: the agent whose chat the plugin saves: the keyed one (_own), else this folder's agent on the computer's
    sign-in."""
    return _own(inp) or _chat_folder_sess(inp)


def _chat_cred(agent):
    """XLI-621: the credential of agent's chat calls (the chatstash read, chat_save): a folder agent's is the computer's
    sign-in naming its folder and session; a keyed agent's is its key file. None when there is none."""
    return _status_cred(agent)[0]
