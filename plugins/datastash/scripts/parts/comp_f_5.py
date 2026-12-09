def _plain_line(msg, max_len=300):
    msg = re.sub(r"\s+", " ", "".join(ch for ch in msg if unicodedata.category(ch)[0] != "C")).strip()
    msg = re.sub(r"(datastash computer remove [A-Za-z0-9._@-]+|datastash computers|datastash logout|datastash sync)",
                 r"**\1**", msg[:max_len])
    return msg


def computer_step_prompt(inp, shape, prompt):
    """UserPromptSubmit: the person's whole prompt `datastash computers` / `datastash computer remove NAME`, handed to the
    checker. (line, AI, block) or None."""
    got = computers_prompt_of(prompt)
    if got is None:
        return None
    if got == "usage":
        return COMPUTER_USAGE_LINE, None, True
    if not login_present() or fleet_login() is not None:
        return FLEET_NO_LOGIN_LINE, None, True
    kind, data = ("computers_list", {}) if got[0] == "list" else ("computer_remove", {"name": got[1]})
    if not start_check(shape, kind, prompt, data):
        return COMPUTER_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Checking."), False
