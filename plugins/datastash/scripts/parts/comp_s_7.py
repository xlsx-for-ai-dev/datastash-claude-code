def cmd_logout(args):
    """Sign this computer out: datastash revokes the login (its refresh token and every access token stop at once) and
    the keychain item and local files go. XLI-489: the person's step (cli_person_here, or their typed "datastash logout"
    in Claude Code, which the checker runs); from an agent's tool call the fixed Not done line."""
    if args:
        die("usage: datastash logout")
    if not cli_person_here():
        print(_plain_typed(PERSON_ONLY_LINE))
        return 1
    for line in logout_lines():
        print(line)
    return 0


def logout_lines():
    """The sign-out itself (the CLI's and the checker's one body): the person's lines."""
    rt = refresh_token()
    revoked = None
    if rt is not None:
        try:
            _st, _ct, text = http("POST", DEVICE_LOGOUT_PATH, body={"refresh_token": rt}, timeout=30)
            revoked = bool(json.loads(text).get("revoked"))
        except (ApiError, ValueError, AttributeError, urllib.error.URLError, httpclient.HTTPException, OSError):
            revoked = None
    finish_pending_signouts()  # XLI-530 review 3: an extra sign-in whose sign-out did not go through, tried once more
    _forget_login()
    if rt is None:
        return ["signed out: this computer was not signed in"]
    if revoked is None:
        return ["signed out on this computer; datastash could not be reached, so also sign it out on the account page "
                f"({ORIGIN}/account, Signed-in computers)"]
    return ["signed out: this computer's datastash login is stopped"]


# XLI-310 (EPM M2 on a69057f): Claude Code runs the connector's headersHelper with CLAUDE_CODE_MCP_SERVER_URL set to the
# connector's url (and CLAUDE_CODE_MCP_SERVER_NAME); a Bash tool call never gets it. The helper gives the token only when
# it is there. It is a marker, not a secret: a command that sets it, or reads the login's files, still reaches the token,
# so the PreToolUse hook also denies a tool call that runs the helper or reads those files (token_tool_deny), and the
# README says what a process in the terminal can reach.
CONNECTOR_URL = ORIGIN + "/mcp"


def connector_helper_call():
    """True when this run looks like Claude Code's headersHelper for the datastash connector."""
    url = os.environ.get("CLAUDE_CODE_MCP_SERVER_URL")
    return isinstance(url, str) and url.rstrip("/") == CONNECTOR_URL
