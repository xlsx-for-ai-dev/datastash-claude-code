SIGN_IN_NOTE = "datastash note (local sign-in check; information only)"


LOGIN_HINT = "A datastash page opened in your browser. Type the code shown there and press Approve."
# 0.2.0: the plugin starts the sign-in itself and shows the person the link and code (SessionStart systemMessage); once
# approved, a session that started signed out needs one reconnect of the connector (Claude Code 2.1.329 never redials a
# connector that failed at its start on its own; /mcp reconnect re-runs the headersHelper). New sessions connect alone.
# XLI-427 (owner 11-28, no /mcp step ever): after a sign-in the person sees only "Done."; the AI is told the datastash
# command works now and new sessions connect by themselves, and never to send the person to /mcp.
RESTART_LINE = "Done."
CONNECT_LINE = RESTART_LINE
NO_MCP_AI = ("The datastash command works now, and new sessions connect the datastash connector by themselves. Never ask "
             "the person for /mcp, Authenticate or a reconnect; until the connector's tools are here, use the datastash "
             "command.")
AI_SHOWN_NOTE = (f"{SIGN_IN_NOTE}: this computer is not signed in to datastash yet, so the datastash connector is not "
                 "connected. The plugin itself has shown the person a sign-in link and code; there is nothing for you to "
                 "start. Run datastash login only if the person asks for the code again (it shows the same code, never a "
                 "second sign-in). Never ask the person for the code or any token. Once they approve, the datastash "
                 "command works at once and new sessions connect the datastash connector by themselves. Never ask the "
                 "person for /mcp, Authenticate or a reconnect.")
AI_FALLBACK_NOTE = (f"{SIGN_IN_NOTE}: this computer is not signed in to datastash and the plugin could not start the "
                    "sign-in just now. Before the first datastash use, run datastash login and tell the person, in plain "
                    "words, what it says to do. Never ask the person for the code or any token.")
