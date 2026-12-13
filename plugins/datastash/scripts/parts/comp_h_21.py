# XLI-530 (review ruling 3): the first words of every line the prompt hook refuses with (nothing done): such a line keeps
# its own plain first line and never gets NOT_ERROR_HEAD
REFUSAL_HEADS = ("Not done", "Not saved", "Not sent", "Not finished", "Not removed", "Not switched", "Not deleted", "Nothing was", "Couldn't reach datastash", "Nothing changed", "That's the example address",
                 "Your last line was still in the input box", "datastash could not", "Datastash isn't installed",
                 "This is your datastash main session, not an agent", "Type ")


def is_refusal_line(reason):
    """True when a blocked prompt's reason is a refusal (REFUSAL_HEADS), by its first words."""
    first = reason.lstrip().replace("*", "") if isinstance(reason, str) else ""
    return any(first.startswith(h) for h in REFUSAL_HEADS)


def not_error_head(text):
    """XLI-530 item 2: a blocked prompt's reason shows under Claude Code's "UserPromptSubmit operation blocked by hook:"
    heading, which reads as a failure; a success or information block's first words are NOT_ERROR_HEAD. A refusal keeps
    its own plain first line (review ruling 3). Any other output passes as it is."""
    try:
        obj = json.loads(text) if isinstance(text, str) and text.strip() else None
    except ValueError:
        return text
    if not (isinstance(obj, dict) and obj.get("decision") == "block" and isinstance(obj.get("reason"), str)):
        return text
    if is_refusal_line(obj["reason"]):
        return text
    if not obj["reason"].startswith(NOT_ERROR_HEAD):
        obj["reason"] = f"{NOT_ERROR_HEAD}\n{obj['reason']}"
    return json.dumps(obj) + ("\n" if text.endswith("\n") else "")
