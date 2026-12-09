def send_beat(agent, key, project):
    body = {"workbook_id": agent["workbook_id"], "state": "running"}
    if project:
        body["project"] = _project_name(project)
    return api_json("POST", HEARTBEAT_PATH, key, body=body, timeout=20)


def _poll_beat_covers(live, now=None):
    """XLI-473: a poll beat datastash confirmed (its answer carried last_seen) recently enough that no separate beat is
    needed now."""
    at = live.get("poll_beat")
    now = time.time() if now is None else now
    return isinstance(at, (int, float)) and now - at < POLL_BEAT_COVERS_SECONDS


def _beat_loop(agent, project, live, stop):
    """The listening heartbeat: about every BEAT_SECONDS while the listener polls with a key (live["key"]); none while
    parked. XLI-473: none either while the listener's own polls count as the beat (live["poll_beat"], confirmed by
    datastash); it is only the fallback then, looked at again (locally) every POLL_BEAT_COVERS_SECONDS. Every error is
    caught here: the heartbeat can never stop or slow the listener."""
    grace = min(POLL_BEAT_GRACE_SECONDS, BEAT_SECONDS)  # the first poll's beat is waited for once, at start
    while True:
        wait = BEAT_SECONDS
        try:
            key = live.get("key")
            if key and shares_from(agent) and grace > 0 and not _poll_beat_covers(live):
                wait, grace = grace, 0  # the listener has just started polling: give its first poll's beat a moment
            elif key and shares_from(agent) and _poll_beat_covers(live):
                wait = min(BEAT_SECONDS, POLL_BEAT_COVERS_SECONDS)  # the polls are the beat: none sent
            elif key and shares_from(agent):  # XLI-328 card 3: a private agent's presence stays on this computer
                send_beat(agent, key, project)
            else:
                wait = min(BEAT_SECONDS, PARK_CHECK_SECONDS)  # not polling yet, or parked: look again soon, no beat
        except ApiError as e:
            if e.status == 404:
                wait = BEAT_NOT_FOUND_SECONDS
        except Exception:  # noqa: BLE001 (the heartbeat must never end the listener)
            pass
        if stop.wait(wait):
            return


def start_beat(agent, project, live, stop=None):
    stop = stop if stop is not None else threading.Event()
    try:
        threading.Thread(target=_beat_loop, args=(agent, project, live, stop), daemon=True,
                         name="datastash-beat").start()
    except Exception:  # noqa: BLE001 (no thread: the listener runs without a heartbeat)
        return None
    return stop


# ------------------------------------------------------------------ XLI-375 P1: agents set up by the plugin, approved by the person
# Owner 11-22: "list the agents all at once for the user to approve and they should approve any new agents"; "All agents
# at once at install." After this computer's one datastash login, the plugin (never the model) finds the folders Claude
# Code was used in during the last 30 days, registers one agent per folder over the REST door on that login and keeps
# each agent_id here, with no key. The person allows them on https://getdatastash.com/agents (the install opens it).
# What the model can reach decides nothing here: which folders come only from Claude Code's own transcript folders; no
# prompt, stdin, argument or environment value names a folder, an agent, an approval or a key; the approval and the key
# come only from datastash's answers. Running these commands by hand does exactly what the hooks do, no more.
AGENTS_URL = ORIGIN + "/agents"
