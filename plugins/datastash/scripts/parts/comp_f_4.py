def fleet_list_lines(keys):
    if not isinstance(keys, list):
        return FLEET_FAILED_LINE
    if not keys:
        return "No fleet keys yet. Type **dds fleet-key create NAME** to make one."
    out = ["Fleet keys:"]
    for k in keys[:50]:
        if not isinstance(k, dict) or not isinstance(k.get("name"), str):
            continue
        state = ("revoked" if k.get("revoked_at") else "expired" if k.get("expired")
                 else f"adds machines until {k['expires_at']}" if k.get("expires_at") else "no expiry")
        ms = [m for m in k.get("machines") or [] if isinstance(m, dict)]
        live = sum(1 for m in ms if m.get("signed_in") is True)
        out.append(f"- {k['name']}: {state}; {live} of {len(ms)} machine{'' if len(ms) == 1 else 's'} signed in")
        for m in ms[:20]:
            nm = fleet_machine_name(m.get("device_name"))
            out.append(f"    {nm}: {'signed in' if m.get('signed_in') is True else 'signed out'}")
    return "\n".join(out)


def fleet_machine_name(v, max_len=60):
    return re.sub(r"[^\w .:/@()-]", "", v)[:max_len] if isinstance(v, str) and v else "a machine"


def fleet_step_prompt(inp, shape, prompt):
    """UserPromptSubmit: the person's whole prompt `datastash fleet-key ...`, handed to the checker. (line, AI, block)."""
    got = fleet_prompt_of(prompt)
    if got is None:
        return None
    if got == "usage":
        return FLEET_USAGE_LINE, None, True
    if not login_present() or fleet_login() is not None:
        return FLEET_NO_LOGIN_LINE, None, True
    data = {}
    if got[0] == "create":
        own = _own(inp)
        aid = own.get("agent_id") if isinstance(own, dict) else None
        fa = folder_agent_here(project_of(inp), this_session(inp)) if own is None else None
        if not isinstance(aid, str) and fa is None:
            keyed = _keyed_agents()
            aid = keyed[0].get("agent_id") if keyed else None
        if not isinstance(aid, str) and fa is None:
            return FLEET_NO_AGENT_LINE, None, True
        # XLI-576: on the computer's sign-in this folder's agent signs (its id is asked for by the checker)
        data = {"name": got[1], "expires": got[2]}
        data.update({"folder": fa["computer"], "sid": shape[0]} if fa is not None else {"agent_id": aid})
    elif got[0] == "revoke":
        data = {"name": got[1]}
    if not start_check(shape, "fleet_" + got[0], prompt, data):
        return FLEET_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Checking."), False


# --- XLI-419 sign-in batch (plugin 1.0.40): the person's computers. `datastash computers` lists the account's computer
# sign-ins (name, OS, last seen, agents, how each signed in, signed in or out with when and why); `datastash computer
# remove NAME` signs one out for good and frees its agent names. Both are the person's own typed lines, checked by the
# checker; the remove is signed with this computer's login answer key (agent id = the login's own grant id, so a
# computer with no agent can still free a name). Never this computer itself (the server refuses it).
COMPUTERS_PATH = "/api/v1/device/computers"
COMPUTER_REMOVE_PATH = "/api/v1/device/computer/remove"
COMPUTER_REMOVE_ACTION = "computer_remove"
COMPUTER_NAME_RE = r"[A-Za-z0-9][A-Za-z0-9._@-]{0,59}"
COMPUTER_STEP_KINDS = ("computers_list", "computer_remove")
COMPUTERS_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+(computers|computer\s+list|computer\s+remove)(?:\s+(.*?))?\s*", re.I | re.S)
COMPUTER_USAGE_LINE = ("Not done. Type **dds computers** to see this account's computers, or "
                       "**dds computer remove NAME** to remove one.")
COMPUTER_FAILED_LINE = "Not done: datastash could not be reached. Try again in a minute."
# Why a sign-in ended, as the person reads it (the server's x.device_grants.revoked_why; src/agents/computers.ts).
SIGNED_OUT_WHY = {"copied": "its sign-in was copied", "logout": "signed out with datastash logout",
                  "sign_out": "signed out on the datastash site", "fleet_key_revoked": "its fleet key was revoked",
                  "computer_remove": "removed", "stop_all": "every computer was signed out"}


def signed_out_why_text(why):
    return SIGNED_OUT_WHY.get(why, "signed out") if isinstance(why, str) else "signed out"


def computers_prompt_of(text):
    """The person's whole prompt: ("list",), ("remove", name), "usage" for a malformed one, else None."""
    m = COMPUTERS_PROMPT_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 200 else None
    if not m:
        return None
    verb, rest = ("remove" if m.group(1).lower().endswith("remove") else "list"), (m.group(2) or "").strip()
    if verb == "list":
        return ("list",) if not rest else "usage"
    return ("remove", rest) if re.fullmatch(COMPUTER_NAME_RE, rest) else "usage"


def computer_action(name):
    return f"{COMPUTER_REMOVE_ACTION}:{name.lower()}"


def _plain_cell(v, max_len=60):
    return re.sub(r"[^\w .:/@()-]", "", v)[:max_len] if isinstance(v, str) else ""


def _day_of(iso):
    return iso[:10] if isinstance(iso, str) and re.match(r"\d{4}-\d{2}-\d{2}", iso) else ""


def _ago_of(iso, now=None):
    """'12 days ago', '3 hours ago', 'just now' (as the server's agoText), or 'never'."""
    try:
        import calendar
        t = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return "never"
    s = max(0, int((now or time.time()) - t))
    unit = lambda n, w: f"{n} {w}{'' if n == 1 else 's'} ago"  # noqa: E731
    if s < 120:
        return "just now"
    if s < 7200:
        return unit(s // 60, "minute")
    if s < 2 * 86400:
        return unit(s // 3600, "hour")
    return unit(s // 86400, "day")


def computers_lines(items):
    if not isinstance(items, list):
        return COMPUTER_FAILED_LINE
    items = [c for c in items if isinstance(c, dict) and isinstance(c.get("name"), str)]
    if not items:
        return "No computers are signed in to this account."
    out = ["Computers:"]
    for c in items[:50]:
        name, cid = _plain_cell(c["name"]) or "a computer", _plain_cell(c.get("id"), 8)
        os_ = _plain_cell(c.get("os"), 30)
        agents = [_plain_cell(a, 40) for a in (c.get("agents") or []) if isinstance(a, str)][:10]
        how = c.get("how") if c.get("how") in ("email code", "fleet key") else None
        if c.get("state") == "signed out":
            state = f"signed out {_day_of(c.get('signed_out_at'))} ({_plain_cell(c.get('why'), 60) or 'signed out'})"
        else:
            state = "signed in" + (f" by {how}" if how else "")
        bits = [state, f"last seen {_ago_of(c.get('last_seen'))}",
                ("agents: " + ", ".join(agents)) if agents else "no agents"]
        head = f"- **{name}**" + (f" ({os_}" + (f", id {cid}" if cid else "") + ")" if os_ or cid else "")
        out.append(head + ": " + "; ".join(bits) + (" (this computer)" if c.get("this_computer") is True else ""))
    out.append("To remove one, type **dds computer remove NAME**.")
    return "\n".join(out)
