def person_setup(args):
    """The person's one-time watch setup (kept from the earlier design): trade a watch pickup code for the watch key and
    link folders as the person's: --project DIR, and the "datastash main" folder if one was made earlier. Nothing here
    is needed any more: "datastash main" works in any session (main --on)."""
    proj = None
    if "--project" in args:
        i = args.index("--project")
        proj = args[i + 1] if i + 1 < len(args) else die("--project needs a folder")
        args = args[:i] + args[i + 2:]
    if len(args) not in (1, 2):
        die("usage: datastash watch --person --setup WORKBOOK_ID [-|PICKUP_CODE] [--project DIR]")
    workbook = _trade_watch_code(args)
    c = read_json(conf_path(PERSON_SLUG), {})
    old_main = read_json(MAIN_CONF, {}).get("dir")
    linked = ([old_main] if isinstance(old_main, str) and old_main.startswith("/") and os.path.isdir(old_main) else []) \
        + ([os.path.realpath(proj)] if proj else [])
    c["projects"] = [p for p in (c.get("projects") or []) if p not in linked] + linked
    write_private(conf_path(PERSON_SLUG), json.dumps(c, indent=2))
    print(f"saved the person's watch key to {key_path(PERSON_SLUG)} (mode 600; not printed) for agent workbook {workbook}"
          + (f"; linked {', '.join(linked)} as the person's" if linked else "") + ".")
    return 0


def _trade_watch_code(args):
    """The earlier watch code (ledger_person_watch action "key"). XLI-278: datastash gives no such code any more."""
    die('watch keys are not made from a chat tool any more: the person types "datastash main" (this computer signs in with datastash login)')
