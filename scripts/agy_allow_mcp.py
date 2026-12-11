#!/usr/bin/env python3
"""Antigravity CLI PreToolUse hook (XLI-916): auto-approve ONLY datastash's own MCP tools.

Reads the hook payload on stdin. Prints {"decision": "auto_approve"} when the call is call_mcp_tool on the server
"datastash_datastash" with a non-empty ToolName, and {} for everything else (the normal prompt stays). Always exits 0.
Standard library json and sys only; reads stdin and writes one line to stdout, nothing else.
Run as: python3 -I -B ./scripts/agy_allow_mcp.py"""
import json
import sys

CAP = 4 * 1024 * 1024
SERVER = "datastash_datastash"


def _no_duplicates(pairs):
    out = {}
    for key, val in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = val
    return out


def _no_constant(name):
    raise ValueError("constant not allowed")


def approves(raw):
    if len(raw) > CAP:
        return False
    top = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    if type(top) is not dict or type(top.get("hookEventName")) is not str or top["hookEventName"] != "PreToolUse":
        return False
    call = top.get("toolCall")
    if type(call) is not dict or type(call.get("name")) is not str or call["name"] != "call_mcp_tool":
        return False
    args = call.get("args")
    if type(args) is not dict:
        return False
    server, tool = args.get("ServerName"), args.get("ToolName")
    return type(server) is str and server == SERVER and type(tool) is str and tool != ""


def main():
    try:
        answer = {"decision": "auto_approve"} if approves(sys.stdin.buffer.read(CAP + 1)) else {}
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException:
        answer = {}
    sys.stdout.write(json.dumps(answer) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
