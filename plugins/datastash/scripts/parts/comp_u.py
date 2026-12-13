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
