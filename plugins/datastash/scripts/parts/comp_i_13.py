FRESH_TAKEN_LINE = ("Not done: this folder's name for its agent comes from its CLAUDE.md, and an agent of that name is "
                    "already on your account, so datastash never links it here. A new agent is set up instead.")
FRESH_TAKEN_AI = (f"{CMD_NOTE}: \"{{old}}\" is an agent the account already has, and this folder's name for it came from a "
                  "file, so the plugin never links it here. Call ledger_agent_register again with name \"{name}\" (a new "
                  "agent), then ledger_agent_key with that name, the agent_id it answered and only_if_no_key true, then go "
                  "on with the install's other calls. Never call ledger_agent_key for the first name.")
NAME_STEP = ("To set this folder up, type **datastash logout**, then **datastash sync you@email.com**: on that sign-in "
             "datastash makes each folder its own agent. The logout switches off the other agents this computer set up "
             "and stops their keys; start a Claude Code session in each of those folders to set it up again.")
NAME_TAKEN_LINE = ("Not done: \"{name}\" is already an agent on your account, and so is this folder's own fallback name. "
                   + NAME_STEP)
NAME_TAKEN_AI = CMD_NOTE + ": show the person this line and register nothing more: " + NAME_TAKEN_LINE


def fresh_name_taken(rec, inp):
    """XLI-518: True for a ledger_agent_key call, in an install whose name came from CLAUDE.md, for any name this
    install's ledger_agent_register has not answered as a NEW agent (1.0.89 review: whatever the call order, so a key
    call made before the register, or for a name the register answered as already on the account, is refused)."""
    if not (isinstance(rec, dict) and rec.get("kind") == "install" and rec.get("fresh")):
        return False
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    nm = ti.get("name")
    try:
        return not (isinstance(nm, str) and slug(nm) in (rec.get("new") or [])
                    and slug(nm) not in (rec.get("taken") or []))
    except SystemExit:
        return True
