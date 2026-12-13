# /datastash:uninstall (XLI-956): only the person's own TYPED yes (person gate and checker) uninstalls datastash from THIS
# computer; it deletes nothing (no network call, nothing in datastash's folder, no keychain item), so a reinstall finds it
# all. `datastash remove NAME` (typed) takes one agent out, signed by this computer's login itself.
AGENT_REMOVE_PATH = "/api/v1/device/agent/remove"
AGENT_REMOVE_ACTION = "agent_remove"
YES_RE = re.compile(r"\s*(yes|y)[.!]?\s*", re.I)  # the server takes exactly these words (x-live YES_FORMS)
NO_RE = re.compile(r"\s*(no|n|nope|cancel|stop|never ?mind|nevermind|don'?t|do not)[.!]?\s*", re.I)
REMOVE_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+remove(?:\s+(.*?))?\s*", re.I | re.S)
# XLI-956: THE WORDS TABLE, each line once with its id (MausBot's line after Done: MAUSBOT_NO_ANSWER_LINE, unchanged).
# The owner-approved words (12-13, ops/plans/xli-956-wording-approved.md), shipped verbatim.
UNINSTALL_QUESTION = "Type **yes** to uninstall datastash from this computer. Your sign-in, workbooks and agents are kept."  # U-Q
UNINSTALL_QUESTION_OUT = "Type **yes** to uninstall datastash from this computer. Your workbooks and agents are kept."  # U-Q-OUT
NOTHING_DELETED_LINE = "Nothing changed."  # U-NO
NOTHING_DELETED_AI = (f"{CMD_NOTE}: the person did not answer yes to the uninstall question, so the plugin changed "  # U-NO-AI
                      f"nothing and closed the question; it showed them \"{NOTHING_DELETED_LINE}\" Answer their message "
                      "as usual and say nothing more about the uninstall unless they ask.")
UNINSTALL_RUN_LINE = "Uninstalling datastash from this computer. Nothing in your account is deleted."  # U-RUN
UNINSTALL_DONE_LINE = "Plugin uninstalled. Your sign-in, workbooks and agents are still here."  # U-DONE (owner's words)
UNINSTALL_DONE_OUT_LINE = "Plugin uninstalled. Your workbooks and agents are still here."  # U-DONE-OUT (owner's words)
UNINSTALL_WAIT_LINE = "Timers and mail for this computer's agents wait until you install again."  # U-WAIT
UNINSTALL_SKIP_LINE = "Some datastash programs on this computer could not be stopped; restarting the computer stops them."  # U-SKIP
UNINSTALL_STOPPED_LINE = ("Not finished. Your workbooks and agents are kept. Type **/datastash:uninstall** and **yes** "  # U-STOPPED
                          "to finish.")
UNINSTALL_PLUGIN_STOPPED_LINE = ("Not finished. Your workbooks and agents are kept. Type **claude plugin uninstall "  # U-STOPPED-PLUGIN
                                 "datastash@datastash --scope {scope}** in {folder} to finish.")  # (a user copy leaves out the "--scope" and "in" parts)
UNINSTALL_NOCLAUDE_LINE = ("Not finished. Your workbooks and agents are kept. Type **claude plugin uninstall "  # U-NOCLAUDE
                           "datastash@datastash** to finish.")
UNINSTALL_MARKETPLACE_STOPPED_LINE = ("Not finished. Your workbooks and agents are kept. Type **claude plugin marketplace "  # U-STOPPED-MARKET
                                      "remove datastash** to finish.")
INSTALL_OFF_LINE = "These agents are switched off: {names}."  # I-OFF
INSTALL_MISSING_LINE = "These agents are missing: {names}."  # I-MISS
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
