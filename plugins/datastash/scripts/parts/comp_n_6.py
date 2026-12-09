def mcp_tool(key, name, args, timeout=60, path=MCP_PATH):
    """One tools/call on datastash's MCP door (or, with path, the skillstash door) with this key: (is_error, the tool's
    JSON answer)."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    _st, _ct, text = http("POST", path, key=key, body=body, timeout=timeout, accept="application/json, text/event-stream")
    if text.lstrip().startswith(("event:", "data:")):
        text = "\n".join(x[5:].strip() for x in text.splitlines() if x.startswith("data:"))
    msg = json.loads(text)
    res = msg.get("result") if isinstance(msg, dict) else None
    if not isinstance(res, dict):
        raise ValueError("no result")
    blocks = [c.get("text") for c in res.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
    try:
        out = json.loads(blocks[0]) if blocks else {}
    except ValueError:
        out = {"message": blocks[0]}
    return bool(res.get("isError")), out if isinstance(out, dict) else {}


def _github_repos(agent):
    """owner/name of each of the agent's folders whose git origin is on GitHub (read locally)."""
    out = []
    for f in agent.get("projects") or []:
        m = re.search(r"github\.com[:/]([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+?)(?:\.git)?/?$", _git(str(f), "remote", "get-url", "origin"))
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _lookup_failed(svc, sid, why):
    set_offer(svc, state="failed")
    add_outcome(sid, f"The {LOOKUP_LABEL[svc]} feed was not set up: {_clean(why, 300)} It is offered again in the status.")


def _pickup_secret(code, verifier, secret=None):
    form = pickup_form(code, verifier)
    if secret is not None:
        form["secret"] = secret
    _st, _ct, text = http("POST", HOOK_PICKUP_PATH, form=form, accept="text/plain")
    return text.strip()
