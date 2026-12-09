# XLI-723 part B: after an adopt the old agent's key is revoked but its record and key file may still be here; its next
# refused call must not ask datastash for a fresh per-agent key when the computer sign-in already serves that agent.
_SIGNIN_SERVES = {}  # this process's answers: {agent id: (answer, at)}
SIGNIN_SERVES_UNKNOWN_SECONDS = 60  # a no or "no answer" is asked again after this long (XLI-727); a yes is kept
SIGNIN_SERVES_LINE = "key heal: not asked: the computer sign-in serves this agent"
SIGNIN_UNKNOWN_LINE = "key heal: not asked: datastash did not say whether the computer sign-in serves this agent"


def signin_serves(agent, here=None):
    """XLI-723: True when this computer's sign-in (the computer credential) answers this agent's folder (here, else each
    of its linked folders) as this agent's own id; "unknown" when datastash did not answer; else False. A folder with
    no folder agent here (folder_agent_here None) is False with no lookup. Never reads a key."""
    if not computer_cred() or not isinstance(agent, dict):
        return False
    own = agent.get("agent_id")
    if not (isinstance(own, str) and re.fullmatch(AGENT_ID_RE, own)):
        return False
    own = own.lower()
    got = _SIGNIN_SERVES.get(own)
    if got is not None and (got[0] is True or time.time() - got[1] < SIGNIN_SERVES_UNKNOWN_SECONDS):
        return "unknown" if got[0] is None else got[0]
    folders = [here] if here else [p for p in agent.get("projects") or [] if isinstance(p, str) and p]
    out = False
    for f in folders:
        if folder_agent_here(f) is None:
            continue
        aid, reached = _folder_agent_lookup(f)
        if isinstance(aid, str) and aid.lower() == own:
            out = True
            break
        if aid is None and reached in (True, False):  # no usable answer (FOLDER_NOT_FOUND, another id: not this agent)
            out = "unknown"
    _SIGNIN_SERVES[own] = (None if out == "unknown" else out, time.time())
    return out
