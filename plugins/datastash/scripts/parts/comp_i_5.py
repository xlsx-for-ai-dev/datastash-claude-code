def onboard_status_due(inp):
    return onboard_state(_sid(inp)).get("stage") == "status"


def onboard_after_status(inp, ctx):
    """The status answer (ctx from status_prompt_context) with the feature list and the chats ask after it, while this
    session's onboarding waits for its status; ctx unchanged otherwise."""
    sid = _sid(inp)
    if ctx is None or onboard_state(sid).get("stage") != "status":
        return ctx
    if status_phrase(inp.get("prompt")) != ("all", None):
        return ctx
    hours = hours_text()
    pending = hours is None and hours_status() == "running"
    # owner 11-25: the sessions line, then the hours line and the "datastash functions" line, last (no house rules)
    post = "\n\n".join([features_post()] + ([SESSIONS_ON_ONBOARD] if sessions_on() else []) + ([hours] if hours else [])
                        + ([] if pending else [FUNCTIONS_AGAIN_LINE]))
    onboard_set(sid, "done", hours_pending=pending)
    if isinstance(ctx, dict) and ctx.get("show"):
        # the plugin's own block shows no markdown, so this once the status goes through the model with the list after
        # it (both relayed word for word), and the bold renders
        return ONBOARD_RELAY_AI.format(text=ctx["show"] + "\n\n" + post)
    return ctx + " " + ONBOARD_AFTER_STATUS_AI.format(text=post)


def onboard_late_hours(inp):
    """The hours line the counter finished after its step (shown once, at the person's next turn), or None."""
    sid = _sid(inp)
    st = onboard_state(sid)
    if not st.get("hours_pending"):
        return None
    status = hours_status()
    if status == "running":
        return None
    onboard_set(sid, st.get("stage") or "done")
    return "\n".join(([_plain_typed(hours_text())] if status == "ready" else []) + [_plain_typed(FUNCTIONS_AGAIN_LINE)])


def waiting_lines(rec):
    """What waits for the person, from this computer's status copy of the agent's workbook (no network): agents waiting
    for the OK or not listening (with the fix), and datastash's asks; one line each. [] when none or no copy."""
    try:
        c = read_json(conf_path(slug(rec["name"])), {}) if isinstance((rec or {}).get("name"), str) else {}
        wb = c.get("workbook_id") or (rec or {}).get("workbook_id")
        cache = read_status_cache(wb) if isinstance(wb, str) and wb else None
        if cache is None:
            return []
        out = [f"- {x}" for x in listening_lines(cache)]
        out += [WAITING_ASK_LINE.format(text=_clean(a.get("text"), 200)) for a in _person_asks_of(cache)
                if a.get("kind") != "default" and _clean(a.get("text"), 200)]
        return out[:20]
    except Exception:  # noqa: BLE001  never in the install's way
        return []
LIST_HEAD = "Your datastash agents:"
PICK_LINE = "Type the names to remove, separated by commas, or **all**."
CONNECTOR_SAME_LINE = "Your datastash connector in Claude is unchanged."
# 1.0.16 (owner's Mac, 11-25): the uninstall's final result is ONE plain line the model relays word for word (a hook
# note alone is collapsed and missed). Partial: what was removed, and what was not, by name.
UNINSTALL_AGENTS_DONE_LINE = "Done. Datastash is uninstalled from {names}. " + CONNECTOR_SAME_LINE
UNINSTALL_PART_LINE = "Partly done. Datastash is uninstalled from {names}."
UNINSTALL_NONE_LINE = "Not done. Nothing was removed."
NOT_REMOVED_LINE = "Not removed: {names} ({why})."
ELSEWHERE_LINE = "Still to clean up on their own computers when they next start: {names}."
LOCAL_LEFT_LINE = ("Not cleaned up on this computer: {names} (removed from datastash, but their files could not be "
                   "removed here; they go when they next start).")
# 1.0.16: nothing of datastash on this computer (owner's wording): never "did not answer".
NOT_INSTALLED_LINE = "Datastash isn't installed on this agent. Nothing was removed."
INSTALL_DONE_LINE = "Done. Datastash is on for {name}."
WAITING_HEAD = "Waiting for you:"
WAITING_ASK_LINE = "- {text} To answer, type **status**, then the number it shows."
PICK_UNKNOWN_LINE = ("Not done: a name you typed is not on the list, or matches two agents. Nothing was removed. Type the "
                     "names as the list shows them, or all.")
# 1.0.11 stored-name HIGH (PM ruling): "all" alone lists every agent and goes ahead only on the person's typed
# "remove all N" (N = the count shown); an old-style name is never picked by name, and this is its way out.
ALL_HEAD = "This removes all {n} of your datastash agent{s}:"
ALL_CONFIRM_TEXT = "remove all {n}"
ALL_CONFIRM_LINE = 'To go ahead, type exactly: **remove all {n}**. Anything else removes nothing.'
ALL_NOT_CONFIRMED_LINE = "Not done: that was not the confirm text. Nothing was removed."
OLD_STYLE_LINE = "That agent has an old-style name. To remove it, use **/datastash:uninstall all** and confirm."
ALL_CONFIRM_AI = (f"{CMD_NOTE}: the plugin showed the person every agent \"all\" would remove and asked them to type "
                  "the confirm text. Make no more datastash calls; say nothing more; wait for their answer.")
PICK_OLD_LINE = "Not done: {why}. Nothing was removed. " + OLD_STYLE_LINE
VIS_OLD_LINE = "Not done: {why}. Nothing was changed. " + OLD_STYLE_LINE
PICK_REFUSED_LINE = ("Not done: {why}. Nothing was removed. Type the names exactly as the list shows them, separated by "
                     "commas or spaces, or all alone.")
REFUSED_LINE = "Not done: datastash refused it. Nothing changed."
# XLI-390 install fix: every refusal is ONE line that says why, and who refused (the plugin here, or datastash).
NO_STEP_LINE = ("Not done: no /datastash:install or /datastash:uninstall is open in this session, so the plugin sent "
                "nothing. Nothing changed.")
NO_OWN_AGENT_LINE = ("Not done: this session has no datastash agent key on this computer yet, so the plugin sent nothing. "
                     "Type **/datastash:install** again. Nothing changed.")
# 1.0.13 (owner's Mac, 11-24): an uninstall never needs this session to be an agent. The person's typed names are signed
# by any agent of theirs still set up on this computer (note_signer); only when there is none at all is this said. Never
# "type /datastash:install": that would make one more agent.
NO_SIGNER_LINE = NOT_INSTALLED_LINE
NOT_TYPED_LINE = ("Not done: the plugin could not find your typed command in this session's transcript, so it sent "
                  "nothing. Type the command again. Nothing changed.")
USED_LINE = "Not done: that typed command was already used once. Type it again. Nothing changed."
PLUGIN_ERROR_LINE = "Not done: the plugin hit an error on this computer, so it sent nothing. Nothing changed."
BRAKED_LINE = "Not done: too many removals just now. Wait a few minutes, then try again."
NO_ANSWER_KEY_LINE = "Not done: this agent has no datastash answer key yet. Type **/datastash:install** here first."
INSTALL_FAILED_LINE = "datastash could not finish the install here. Type **/datastash:install** again."
OTHERS_FAILED_LINE = "datastash could not reach your other agents just now. Type **/datastash:install** again."
MAIN_HERE_LINE = "This is your datastash main session, not an agent: type **/datastash:install** in an agent's session."
REMOVED_HERE_LINE = ("datastash removed this agent from this computer: its listener, key, settings and local copies are "
                     "gone. Your data in datastash stays.")
