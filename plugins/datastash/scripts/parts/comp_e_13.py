def cmd_heartbeat(args):
    """`datastash heartbeat [STEP [--tab TAB] [--column COLUMN] | off]`: this folder's step heartbeat."""
    if args and args[0] == "run":
        return _step_bg(args[1:])
    if args and args[0] in ("-h", "--help"):
        print(STEP_USAGE)
        return 0
    folder = os.path.realpath(project_of({}))
    if not args:
        st = step_for(folder)
        print(f'heartbeat is on for this folder: step "{disp(st["key"])}" in tab "{disp(st["tab"])}", column '
              f'{disp(st["column"])}' if st else f"heartbeat is off for this folder. {STEP_USAGE}")
        return 0
    s = _step_settings()
    if args == ["off"]:
        s["projects"].pop(folder, None)
        ensure_dirs()
        write_private(STEP_CONF, json.dumps(s))
        print("heartbeat is off for this folder: no step row is touched")
        return 0
    step, tab, column, rest = args[0], STEP_TAB_DEFAULT, "last_seen", args[1:]
    while rest:
        if rest[0] in ("--tab", "--column") and len(rest) > 1:
            tab, column = (rest[1], column) if rest[0] == "--tab" else (tab, rest[1])
            rest = rest[2:]
        else:
            print(STEP_USAGE)
            return 1
    if not all(STEP_NAME_RE.fullmatch(x) and x.strip() for x in (step, tab, column)) or step.startswith("-"):
        print(STEP_USAGE)
        return 1
    if _own_agent({}) is None:
        print("heartbeat: this folder has no datastash agent; nothing changed")
        return 1
    s["projects"][folder] = {"key": step, "tab": tab, "column": column, "at": int(time.time())}
    ensure_dirs()
    write_private(STEP_CONF, json.dumps(s))
    print(f'heartbeat is on for this folder: while this agent uses tools, the row "{disp(step)}" in tab "{disp(tab)}" '
          f'gets {disp(column)} set to now, at most once a minute; a touch never adds a row (add the step row first). '
          f'To stop: datastash heartbeat off')
    return 0
