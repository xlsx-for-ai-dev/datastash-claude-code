def cmd_watch(args):
    def out(line):
        print(line, flush=True)
    if "--once" in args:
        return cmd_watch_once(args)
    if "--person" in args:
        rest = [a for a in args if a != "--person"]
        if rest and rest[0] == "--setup":
            return person_setup(rest[1:])
        if rest:
            die("usage: datastash watch --person  |  datastash watch --person --setup WORKBOOK_ID [-|CODE] [--project DIR]")
        if not _person_allowed(this_session(), session_here()):
            die('only the person\'s datastash main session watches as the person (the person types "datastash main")')
        person = person_for(None)
        if person is None:
            die('the person\'s watch is not set up on this machine (the person types "datastash main")')
        return cmd_listen([], printer=out, forced=person)
    if listen_target(session_here(), me=this_session()) is None:
        die("no agent is linked to this folder (and this computer has not exactly one agent with no folder)")
    return cmd_listen([], printer=out)
