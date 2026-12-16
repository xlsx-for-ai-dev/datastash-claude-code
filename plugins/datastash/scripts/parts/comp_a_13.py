# the plugin never sets it and sends it in no request. It records an agent as private only from datastash's own answer
# to the plugin's own call (register or hello) that says private: true, and forgets it only on
# private: false; a missing field, an error or an answer about another agent changes nothing. In a private folder:
# the connector's headersHelper hands over the agent's own key (D3), never the person's login. Claude Code runs the
# helper with no project folder, so where it can't tell the folder the PreToolUse hook denies the datastash connector
# there (the whole server, as for OFF), unless this very Claude Code process's helper handed that folder's agent key.
# Status, hello's causes, the heartbeat, the map's tab share and lookup feeds stay on this computer; the map, `where`,
# lookup counting, nudges and check-backs keep working. The server enforces private either way (agent_private).
PRIVATE_PATH = os.path.join(CONF, "status-private.json")  # {"agents": {agent_id: {"at", "slug"}}, "field_at"}
PLUGIN_SERVER = "plugin_datastash_datastash"  # the plugin's own connector, the one whose helper this file is
PRIVATE_COMING = 'Private mode is coming. Until then, type "leave {name} off" to keep it off datastash.'
PRIVATE_LINK = "To keep {name} private, type **make {name} private**. Until you do, it is on datastash."
PRIVATE_ALREADY = ('"{name}" is private: datastash shares nothing from it with your other agents. To change that, '
                   "type **make {name} public**.")
PRIVATE_STATUS = ("kept on this machine only: this agent is private, so its status is not shared with your other agents "
                  "(the person changes private by typing **make <name> public**)")
PRIVATE_FEED = "Not set up: a datastash feed would share it with your other agents."
PRIVATE_DENY = ("This folder's agent is private, and this session's datastash connector does not carry its own key, so "
                "no datastash connector call runs here (it would go out as the person). Don't retry it or work around "
                "it: use the datastash command here (`datastash api ...`), which uses the agent's own key. Only the "
                "person changes private, by typing **make <name> public**.")
PRIVATE_REFUSAL = ("{folder}: this folder's agent is private, so it is never put into another folder and no other agent "
                   "is linked here (only the person changes private, by typing **make <name> public**)")


def _private_rec():
    rec = read_json(PRIVATE_PATH, {})
    rec = rec if isinstance(rec, dict) else {}
    agents = rec.get("agents") if isinstance(rec.get("agents"), dict) else {}
    return {"agents": {k.lower(): (v if isinstance(v, dict) else {}) for k, v in agents.items()
                       if isinstance(k, str) and re.fullmatch(AGENT_ID_RE, k)},
            "field_at": rec.get("field_at") if _num_ok(rec.get("field_at")) else None}


def note_private(answer, agent_id, agent_slug=None):
    """Record what datastash's answer to the plugin's own call about agent_id says: private: true records the agent as
    private, private: false forgets it. Anything else (no field, not a boolean, not a dict, another agent's id in the
    answer, no agent asked about) changes nothing. Returns the boolean recorded, or None. Never raises."""
    if not isinstance(answer, dict) or not isinstance(agent_id, str) or not re.fullmatch(AGENT_ID_RE, agent_id):
        return None
    v = answer.get("private")
    if not isinstance(v, bool):
        return None
    said = answer.get("agent_id")
    if said is not None and (not isinstance(said, str) or said.lower() != agent_id.lower()):
        return None
    try:
        ensure_dirs()
        with StateLock("private"):
            rec = _private_rec()
            if v:
                rec["agents"][agent_id.lower()] = {"at": int(time.time()),
                                                   "slug": agent_slug if isinstance(agent_slug, str) else None}
            else:
                rec["agents"].pop(agent_id.lower(), None)
            rec["field_at"] = int(time.time())
            write_private(PRIVATE_PATH, json.dumps(rec))
    except OSError:
        return None
    return v


def private_field_seen():
    """True once a datastash answer carried the private field (card 2 is live): private can be offered."""
    return _private_rec()["field_at"] is not None


def agent_private(agent):
    """True when datastash told this computer that this agent is private."""
    if not isinstance(agent, dict) or is_person(agent):
        return False
    rec = _private_rec()["agents"]
    if not rec:
        return False
    aid = agent.get("agent_id")
    if isinstance(aid, str) and aid:
        return aid.lower() in rec
    return any(v.get("slug") == agent.get("slug") for v in rec.values())  # an older config without its agent_id


def shares_from(agent):
    """True when this agent's sharing calls (status, heartbeat, map tab, feeds) may go to datastash."""
    return not agent_private(agent)
