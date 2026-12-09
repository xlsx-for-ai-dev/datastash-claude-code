def pickup_binding(inp):
    """PreToolUse: the tool input with this machine's code_challenge written in, for a connector call that asks for a
    pickup code; None for any other call. Any code_challenge the AI sent is replaced."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse":
        return None
    name, args = inp.get("tool_name"), inp.get("tool_input")
    if not isinstance(name, str) or not isinstance(args, dict) or not PICKUP_TOOL_RE.fullmatch(name):
        return None
    if not name.endswith("__ledger_agent_key"):
        return strip_challenge(inp)  # XLI-278: datastash gives no main or watch code to any tool; never pass the AI's
    agent = args.get("name")
    if not isinstance(agent, str) or not re.sub(r"[^a-z0-9]+", "", agent.lower()):
        return strip_challenge(inp)  # no file name to keep a verifier under: never pass the AI's own challenge
    return dict(args, code_challenge=new_challenge(f"agent-{slug(agent)}"))


def strip_challenge(inp):
    """Fail closed: a code-asking connector call whose challenge this machine can't set goes out without the AI's
    code_challenge (an agent code is then unbound; main and watch codes are refused by datastash). None otherwise."""
    name, args = (inp.get("tool_name"), inp.get("tool_input")) if isinstance(inp, dict) else (None, None)
    if not isinstance(name, str) or not isinstance(args, dict) or not PICKUP_TOOL_RE.fullmatch(name) or "code_challenge" not in args:
        return None
    return {k: v for k, v in args.items() if k != "code_challenge"}
