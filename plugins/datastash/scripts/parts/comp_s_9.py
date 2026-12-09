LOGIN_STEP_AI = (f"{ONBOARD_NOTE}: the plugin does this step itself once it has checked the person typed it, and shows "
                 "the person its own lines itself, the result included (\"Done.\" or what went wrong). Make no datastash "
                 f"calls and run no command for it; never repeat an email or a code. {SIGNIN_TOOLS_AI} Never ask the "
                 "person for /mcp, "
                 "Authenticate or a reconnect, and never say the connector needs signing in: the datastash command works "
                 "as soon as the plugin says Done., this session's connector tools come with the next session, and new "
                 "and resumed sessions connect by themselves. If you were in the middle of "
                 "other work, carry on with it and say nothing about this line. Otherwise your whole reply is exactly "
                 "this line, word for word (keep its bold): \"{line}\"")
CHECKING_CODE_LINE = "Checking the code."
# XLI-488: the email step's own first line; "Check your email" (or why no code was sent) comes once datastash answered
ASKING_CODE_LINE = "Asking datastash for a code."
CODE_LIMIT_LINE = "Not done: too many sign-in {what}{whose}. No code was sent. Try again in {wait}."
# XLI-435 (1.0.30 review): a line the hook itself already showed the person is shown once: the model never says it again
LOGIN_SHOWN_AI = LOGIN_STEP_AI.split(" If you were in the middle of ")[0] + (
    " The plugin has already shown the person this line, so never repeat, reword or add to it: \"{line}\" If you "
    "were in the middle of other work, carry on with it and say nothing about this line; otherwise end your turn with "
    "no reply text at all.")
# XLI-530 item 2: Claude Code shows a blocked prompt's reason under "UserPromptSubmit operation blocked by hook:" (a
# warning), and a systemMessage as "<event> says: ..." (a notice). A sign-in or install result is never a blocked prompt
# any more; every line the prompt hook still answers by blocking (a refusal, the status answer) starts with these words.
NOT_ERROR_HEAD = "This is not an error. datastash answered this line itself:"
SIGNED_IN_HEAD = "Signed in. Nothing more to do."  # XLI-530 item 2: the one success block, first words
SIGNED_IN_COMPUTER = "Computer: {computer}"
SIGNED_IN_AGENT = "Agent: {agent}"
SIGNED_IN_NO_AGENT = "Agents: each project folder you open gets its own agent by itself."
# XLI-530 item 1: a sign-in typed on a computer that is already signed in
CHECKING_LOGIN_LINE = "Checking this computer's sign-in."
ALREADY_AS_LINE = "Already signed in as {agent} on {computer}."
ALREADY_ON_LINE = "Already signed in on {computer}."
ALREADY_SAME_TAIL = "Nothing changed; nothing more to do."
SWITCH_OTHER_TAIL = ("It signed in with a different email. Nothing changed. To switch this computer to the email you just "
                     "typed, type the same line again within 10 minutes.")
SWITCH_UNKNOWN_TAIL = KEPT_TAIL = "Nothing changed."  # XLI-530 (review 2, ruling 2): can't tell: the sign-in is kept
# XLI-530 (review 2, ruling 3): a wanted switch whose check can't run just now: the code is not used, so it works again
SWITCH_RETRY_LINE = ("Not switched yet: datastash could not check this computer's sign-in just now, so your code was not "
                     "used. Type the same code again in a minute to switch.")
SWITCH_WINDOW = 600
# XLI-530 (review ruling 1): datastash answers whether the typed email is this computer's own account (same or not, never
# an email), with this computer's own sign-in. It can't answer (not reached, or it did not take this computer's sign-in):
CHECK_FAILED_LINE = ("Nothing changed: datastash could not check this computer's sign-in just now. Type the same line "
                     "again in a minute.")
EMAIL_SAME_PATH = "/api/v1/device/email/same"
# XLI-530 item 2: never nothing: a typed sign-in line the checker could not confirm, or one still running at the turn's end
NOT_CONFIRMED_LINE = ("Not done: datastash could not confirm that you typed that line in this session, so nothing was "
                      "sent. Type it again here.")
STILL_CHECKING_LINE = "Still checking that line. Its result shows here at your next message."


def sync_email_of(text):
    """The email in the person's whole prompt `datastash sync <email>`, lower case, else None."""
    m = SYNC_EMAIL_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 300 else None
    return m.group(1).strip().lower() if m else None


def install_email_of(text):
    """XLI-470: the email in the person's whole prompt `/datastash:install <email>` (or `datastash install <email>`),
    lower case, else None."""
    m = INSTALL_EMAIL_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 300 else None
    return m.group(1).strip().lower() if m else None


def sync_code_of(text):
    m = SYNC_CODE_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 80 else None
    return m.group(1) if m else None


BARE_EMAIL_RE = re.compile(r"\s*(" + EMAIL_RE + r")\s*[.]?\s*")
BARE_CODE_RE = re.compile(r"\s*(\d{6})\s*")


def _switch_ask_file():
    return os.path.join(STATE, "signin-switch-ask.json")  # {"salt", "h", "until"}: the open switch question (XLI-530)


def _code_req_computer():
    return os.path.join(STATE, "email-code-computer.json")  # XLI-530 item 4: this computer's open code request


SIGNIN_ASK_LIFE = 600  # XLI-530 (review ruling 2): a bare email or code counts this long after the plugin asked for it


def _signin_ask_path(sid):
    return os.path.join(STATE, f"signin-ask-{sid}.json")  # {"until"}: this session's open ask for the email or the code


def open_signin_ask(sid):
    """XLI-530 (review ruling 2): the plugin itself just asked this session for the email (the session start's ask, the
    answer to a typed dds sync or install on a computer that is not signed in) or for the code (Check your email): for
    the next 10 minutes a bare email or bare 6 digits typed here is that step."""
    if not (isinstance(sid, str) and re.fullmatch(SID_RE, sid)):
        return
    try:
        ensure_dirs()
        write_private(_signin_ask_path(sid), json.dumps({"until": int(time.time()) + SIGNIN_ASK_LIFE}))
    except OSError:
        pass
