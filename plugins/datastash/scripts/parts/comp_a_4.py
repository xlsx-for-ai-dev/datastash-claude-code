def session_for(project_dir, me=None):
    """What this session is: the person's session, an agent, or None (see resolve)."""
    return resolve(project_dir, me=me)[0]


def agent_for(project_dir, me=None):
    """The agent whose key this folder uses, or None: never an agent in the "datastash main" folder or the person's main
    session (see resolve)."""
    s = resolve(project_dir, me=me)[0]
    return s if s is not None and not is_person(s) else None


def person_for(project_dir, me=None):
    """The person's session config: with None, whenever the watch is set up here; with a folder, only when that folder
    is the person's session (see resolve)."""
    if project_dir is None:
        return _person_conf()
    s = resolve(project_dir, me=me)[0]
    return s if s is not None and is_person(s) else None


def watch_spec(agent):
    """(path, params, item key) for what the listener watches: the agent's inbox, or the person's watch."""
    if is_person(agent):
        return PERSON_WATCH_PATH, {"workbook_id": agent["workbook_id"]}, "items"
    return INBOX_PATH, {"workbook_id": agent["workbook_id"]}, "messages"


def item_id_and_new(agent, item):
    """(id, is_new) for one answered message: new while its status is "new". A person watch item is always an arrival."""
    if is_person(agent):
        if item.get("source") == "hidden":
            mid = item.get("message_id")
            return (None if mid is None else f"h{mid}"), True
        if item.get("source") == "team":
            rid = item.get("row_id")
            return (None if rid is None else f"t{rid}"), True
        mid = item.get("message_id")
        return (None if mid is None else f"m{mid}"), True
    mid = item.get("message_id")
    return (None if mid is None else str(mid)), item.get("status") == "new"
