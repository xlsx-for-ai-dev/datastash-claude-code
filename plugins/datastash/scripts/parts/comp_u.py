# /datastash:uninstall (XLI-956): only the person's own TYPED yes (person gate and checker) uninstalls datastash from THIS
# computer; it deletes nothing (no network call, nothing in datastash's folder, no keychain item), so a reinstall finds it
# all. `datastash remove NAME` (typed) takes one agent out, signed by this computer's login itself.
AGENT_REMOVE_PATH = "/api/v1/device/agent/remove"
AGENT_REMOVE_ACTION = "agent_remove"
YES_RE = re.compile(r"\s*(yes|y)[.!]?\s*", re.I)  # the server takes exactly these words (x-live YES_FORMS)
NO_RE = re.compile(r"\s*(no|n|nope|cancel|stop|never ?mind|nevermind|don'?t|do not)[.!]?\s*", re.I)
REMOVE_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+remove(?:\s+(.*?))?\s*", re.I | re.S)
# XLI-956: THE WORDS TABLE, each line once with its id (MausBot's line after Done: MAUSBOT_NO_ANSWER_LINE, unchanged).
UNINSTALL_QUESTION = ("Type **yes** to uninstall datastash from this computer. Your sign-in, workbooks and agents are kept. "  # U-Q
                      "To hand this computer to someone else, first sign it out: type **datastash logout** here, then type "
                      "**/datastash:uninstall** again.")
UNINSTALL_QUESTION_OUT = "Type **yes** to uninstall datastash from this computer. Your workbooks and agents are kept."  # U-Q-OUT
NOTHING_DELETED_LINE = "Nothing changed."  # U-NO
NOTHING_DELETED_AI = (f"{CMD_NOTE}: the person did not answer yes to the uninstall question, so the plugin changed "  # U-NO-AI
                      f"nothing and closed the question; it showed them \"{NOTHING_DELETED_LINE}\" Answer their message "
                      "as usual and say nothing more about the uninstall unless they ask.")
UNINSTALL_RUN_LINE = "Uninstalling datastash from this computer, and nothing in your datastash account is being deleted."  # U-RUN
UNINSTALL_DONE_LINE = "Plugin uninstalled. Your sign-in, workbooks and agents are still here."  # U-DONE (owner's words)
UNINSTALL_DONE_OUT_LINE = "Plugin uninstalled. Your workbooks and agents are still here."  # U-DONE-OUT (draft, for the owner's wording batch)
UNINSTALL_WAIT_LINE = "Timers and mail for your agents on this computer wait on datastash until you install again."  # U-WAIT
UNINSTALL_SKIP_LINE = "Some datastash programs on this computer could not be stopped; restarting the computer stops them."  # U-SKIP
UNINSTALL_STOPPED_LINE = ("Not finished: the uninstall stopped while {step}. Your workbooks and agents are kept. Type "  # U-STOPPED
                          "**/datastash:uninstall** and **yes** to finish it.")
UNINSTALL_STEP_NAMES = {"stop_programs": "stopping datastash's programs", "autoupdate": "putting auto-update back",  # step names
                        "mausbot": "removing MausBot's settings"}
UNINSTALL_PLUGIN_STOPPED_LINE = ("Not finished: the uninstall stopped while uninstalling the plugin. Your workbooks and "  # U-STOPPED-PLUGIN
                                 "agents are kept. Type **claude plugin uninstall datastash@datastash --scope {scope}** in "
                                 "{folder} to finish.")  # (a user copy leaves out the "--scope" and "in" parts)
UNINSTALL_NOCLAUDE_LINE = ("Not finished: Claude Code's `claude` command was not found, so the plugin is still installed. "  # U-NOCLAUDE
                           "Your workbooks and agents are kept. Type **claude plugin uninstall datastash@datastash** to finish.")
UNINSTALL_MARKETPLACE_STOPPED_LINE = ("Not finished: datastash is uninstalled from this computer except for its marketplace "  # U-STOPPED-MARKET
                                      "entry. Your workbooks and agents are kept. Type **claude plugin marketplace remove "
                                      "datastash** to finish.")
INSTALL_OFF_LINE = "These agents are switched off: {names}."  # I-OFF (ends after the names: see the XLI-956 P commit)
INSTALL_MISSING_LINE = "These agents are missing from datastash: {names}."  # I-MISS
REMOVE_USAGE_LINE = "Not done. Type **dds remove NAME** with the agent's name, like **dds remove builder**."
REMOVE_FAILED_LINE = "Not done: datastash could not be reached. Try again in a minute."
REMOVE_SIGN_IN_LINE = ("Not done: this computer is not signed in to datastash. Type **dds sync you@email.com** "
                       "first. Nothing was removed.")
REMOVE_DONE_LINE = "**{name}** is removed from datastash."
UNINSTALL_STEP_KINDS = ("uninstall_all", "agent_remove")

# XLI-987: `dds delete my account EMAIL` deletes the person's datastash account on their own typed proof only. Rule A, the
# same on x-live: ASCII only, whitespace collapsed, A-Z lower-cased (never str.lower or casefold), a strict email.
ACCOUNT_DELETE_PATH = "/api/v1/device/account/delete"
ACCOUNT_DELETE_ACTION = "account_delete"
# the run's own resume after a 5xx or no answer (its secret, no login). The account delete's own, since the narrow
# uninstall (XLI-956) calls no server delete. UNINSTALL_ALL_* are the names the XLI-987 tests use: the resume, and the
# old start the account delete must never call.
ACCOUNT_DELETE_RESUME_PATH = "/api/v1/device/uninstall-all/resume"
UNINSTALL_ALL_RESUME_PATH = ACCOUNT_DELETE_RESUME_PATH
UNINSTALL_ALL_PATH = "/api/v1/device/uninstall-all"
ACCOUNT_DELETE_PREFIX_RE = re.compile(r"\s*(?:datastash|dds)\s+delete\s+my\s+account(?:\s|$)", re.I | re.A)
ACCOUNT_DELETE_EMAIL_RE = re.compile(r"[a-z0-9._%+-]{1,64}@(?:[a-z0-9-]{1,63}\.)+[a-z]{2,24}")
_ASCII_LOWER = {c: c + 32 for c in range(65, 91)}
# The owner's words (approved 12-13, verbatim): {email} is the person's typed, cleaned email (the example address when
# they typed none that is good); {workbooks} is their count ("12 workbooks", "1 workbook")
ACCOUNT_DELETE_EXAMPLE = "you@email.com"
ACCOUNT_DELETE_W1 = "Permanently deleting {email} and its {workbooks}."
ACCOUNT_DELETE_W2 = "Not deleted. Type **dds delete my account {email}** on your own computer."
ACCOUNT_DELETE_W3 = "Deleted {email}. Every computer is signed out."
ACCOUNT_DELETE_W4 = "Not deleted. Type **dds delete my account {email}**, using the email you sign in with."
ACCOUNT_DELETE_W5 = "Not deleted. Email hello@xlsx-for-ai.dev from your account's email."
ACCOUNT_DELETE_W6 = "Not deleted. Type the email in plain letters."
ACCOUNT_DELETE_W7 = "Couldn't reach datastash. Try again in a minute."
# for the owner (a draft, not in the approved list): the check could not start
ACCOUNT_DELETE_NOT_STARTED_LINE = "Couldn't start the delete. Try again in a minute."
# the server's refusal codes that have an approved line of their own (it sends the example address, never the email)
ACCOUNT_DELETE_CODE_LINES = {"fleet_login": ACCOUNT_DELETE_W2, "bad_email": ACCOUNT_DELETE_W4,
                             "not_this_account": ACCOUNT_DELETE_W4, "needs_sign_in": ACCOUNT_DELETE_W5,
                             "not_finished": ACCOUNT_DELETE_W7}


def account_delete_line(line, email=None, workbooks=None):
    """An approved line with the person's typed email filled in (the example address when there is no good one)."""
    good = isinstance(email, str) and len(email) <= 254 and ACCOUNT_DELETE_EMAIL_RE.fullmatch(email)
    return line.format(email=email if good else ACCOUNT_DELETE_EXAMPLE, workbooks=workbooks)


def account_delete_workbooks(n):
    """W1's {workbooks}: "1 workbook", "12 workbooks"."""
    return f"{n} workbook" if n == 1 else f"{n} workbooks"


def account_delete_parse(text):
    """The person's whole prompt `dds|datastash delete my account EMAIL` (rule A): None when it is not that phrase, else
    (why, cleaned line, email): why is "ok", "ascii" (a letter that is not plain ASCII) or "email" (none, or a bad one)."""
    if not isinstance(text, str) or len(text) > 600 or not ACCOUNT_DELETE_PREFIX_RE.match(text):
        return None
    if not text.isascii():
        return "ascii", None, None
    clean = re.sub(r"[ \t\n\r\f\v]+", " ", text.strip(" \t\n\r\f\v")).translate(_ASCII_LOWER)
    words = clean.split(" ")
    if len(words) == 5 and len(words[4]) <= 254 and ACCOUNT_DELETE_EMAIL_RE.fullmatch(words[4]):
        return "ok", clean, words[4]
    return "email", None, None


def account_delete_refusal(e, email):
    """The line for a refusal datastash answered to the account delete: the approved line for a code that has one (with
    the typed email filled in; a running job, not_finished, is W7), else its own words when it gave them, else its code."""
    body = e.body if isinstance(e.body, dict) else {}
    parts = refusal_parts(body)
    if e.status >= 500 or parts is None:
        return ACCOUNT_DELETE_W7
    code, msg = parts
    if code in ACCOUNT_DELETE_CODE_LINES:
        return account_delete_line(ACCOUNT_DELETE_CODE_LINES[code], email)
    if msg and e.status in (400, 403, 404, 409):
        return _plain_line(body["message"])  # the server's own words, whole
    return server_refused(body, ACCOUNT_DELETE_W7)


def yes_answer(text):
    return isinstance(text, str) and len(text) <= 20 and YES_RE.fullmatch(text) is not None


def remove_name_of(text):
    """The agent name in the person's whole prompt `datastash remove NAME` (brackets or quotes around it dropped), "usage"
    for one with no usable name, else None."""
    m = REMOVE_PROMPT_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 200 else None
    if not m:
        return None
    name = (m.group(1) or "").strip()
    while len(name) >= 2 and name[0] + name[-1] in ('[]', '""', "''", "<>", "“”", "``"):
        name = name[1:-1].strip()
    if not name or len(name) > 64 or "\n" in name or any(unicodedata.category(ch)[0] == "C" for ch in name) \
            or name.lower() in ("agent name", "name", "agent"):
        return "usage"
    return name
