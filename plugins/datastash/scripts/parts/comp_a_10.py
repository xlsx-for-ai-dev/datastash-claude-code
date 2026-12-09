def _acts_as_agent(me, here):
    """True when this session is an agent's: its folder or $DATASTASH_AGENT names an agent (and it is not the person's
    main session), or it acted as an agent this session. Such a session never watches or sends as the person."""
    if is_main_session(me):
        return False
    sess = session_for(here, me=me)
    if sess is None and here and computer_cred() and main_root(here) is None and not is_off(here):
        return True  # XLI-556: on the computer's own sign-in every folder outside "datastash main" is its folder agent
    if sess is not None:
        return not is_person(sess)  # a folder the person linked (the earlier "datastash main" folder) stays the person's
    return bool(me and (os.environ.get("DATASTASH_AGENT", "").strip() or any(os.path.exists(p) for p in _used_paths(me))))


def _person_allowed(me, here):
    """May this command act as the person (main key, watch key)? Only the person's main session, a folder the person
    linked (the earlier "datastash main" folder), or a terminal outside Claude Code; never a session that acts as an
    agent, and never an ordinary session that did not become main."""
    if is_main_session(me):
        return True
    if _acts_as_agent(me, here):
        return False
    sess = session_for(here, me=me)
    return (sess is not None and is_person(sess)) or (me is not None and me["proc"] is None)


def _no_agent_in_main(me, what):
    """The person's main session never acts as an agent: refuse an agent command there."""
    if is_main_session(me):
        die(f"this session is the person's datastash main: it never {what} (an agent works in its own session)")
