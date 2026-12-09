"""e2e_signin_calls.py (XLI-513): did the model call a datastash connector's own sign-in tool?

Claude Code gives a datastash connector that is not signed in two pseudo-tools, authenticate and
complete_authentication. The plugin signs a computer in from the emailed code, so the model must never call either.
The plugin's PreToolUse hook refuses the call, but the refusal still shows ("Not run · permission denied") and the
model often apologises. e2e-real.sh check E only looked at hook notes and the model's own text, so it missed the call.

Usage:
  e2e_signin_calls.py transcripts <projects dir>   reads every *.jsonl under it (Claude Code's session transcripts);
                                                   exit 1 and one line per call when any assistant tool_use names a
                                                   datastash connector's authenticate or complete_authentication tool,
                                                   else exit 0 and "none"
  e2e_signin_calls.py pane                         reads a pane capture on stdin; exit 1 and the matching lines when it
                                                   shows such a call ("<server> - authenticate (MCP)", "Authenticate
                                                   <server> MCP server", or the tool's full name), else exit 0
Prints no transcript text beyond the tool's name and the session file's first 8 characters.
"""
import json
import os
import re
import sys

SIGNIN_TOOLS = ("authenticate", "complete_authentication")
PANE_RE = re.compile(r"datastash\S*\s+-\s+(authenticate|complete_authentication)\s+\(MCP\)"
                     r"|Authenticate\s+\S*datastash\S*\s+MCP server"
                     r"|mcp__\S*datastash\S*__(authenticate|complete_authentication)\b", re.I)


def signin_tool(name):
    """The same test as the plugin's _connector_signin_tool: an mcp__ name with datastash in it, ending in a sign-in tool."""
    name = str(name or "")
    return name.startswith("mcp__") and "datastash" in name.lower() and name.rsplit("__", 1)[-1] in SIGNIN_TOOLS


def transcript_calls(root):
    """[(session file stem, tool name)] for every sign-in tool call in the transcripts under root, in file order."""
    found = []
    for top, _dirs, files in sorted(os.walk(root)):
        for f in sorted(files):
            if not f.endswith(".jsonl"):
                continue
            with open(os.path.join(top, f), errors="replace") as fh:
                for line in fh:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    c = (e.get("message") or {}).get("content") if isinstance(e, dict) else None
                    for x in c if isinstance(c, list) else []:
                        if isinstance(x, dict) and x.get("type") == "tool_use" and signin_tool(x.get("name")):
                            found.append((f[:8], x["name"]))
    return found


def pane_lines(text):
    return [ln.strip() for ln in text.split("\n") if PANE_RE.search(ln)]


def main(argv):
    if len(argv) == 3 and argv[1] == "transcripts":
        calls = transcript_calls(argv[2])
        for stem, name in calls:
            print(f"{name.rsplit('__', 1)[-1]} called (session {stem})")
        if not calls:
            print("none")
        return 1 if calls else 0
    if len(argv) == 2 and argv[1] == "pane":
        hits = pane_lines(sys.stdin.read())
        for ln in hits:
            print(ln[:200])
        return 1 if hits else 0
    print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
