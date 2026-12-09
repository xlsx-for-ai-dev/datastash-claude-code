# Each row: the dds form (what the plugin shows and the skill teaches), the datastash form, and the handler kind the
# prompt hook gives it (typed_command_kind, built from the same matchers the hook's handlers use). Every matcher takes
# "dds" wherever it takes "datastash", so both forms reach the same handler with the same checks (the person gate and
# the typed checker read the prompt as typed). test/test_command_table.py proves every row in both forms.
TYPED_COMMANDS = (
    ("dds install", "datastash install", "install"),
    ("dds install pat@sample.org", "datastash install pat@sample.org", "install_email"),
    ("dds uninstall", "datastash uninstall", "uninstall"),
    ("dds sync", "datastash sync", "sync"),
    ("sync dds", "sync datastash", "sync"),
    ("dds sync pat@sample.org", "datastash sync pat@sample.org", "sync_email"),
    ("dds sync 123456", "datastash sync 123456", "sync_code"),
    ("dds remove web-app", "datastash remove web-app", "remove"),
    ("dds main", "datastash main", "main"),
    ("main dds", "main datastash", "main"),
    ("dds fleet-key create ci", "datastash fleet-key create ci", "fleet_create"),
    ("dds fleet-key list", "datastash fleet-key list", "fleet_list"),
    ("dds fleet-key revoke ci", "datastash fleet-key revoke ci", "fleet_revoke"),
    ("dds computers", "datastash computers", "computers"),
    ("dds computer list", "datastash computer list", "computers"),
    ("dds computer remove laptop", "datastash computer remove laptop", "computer_remove"),
    ("dds off web-app", "datastash off web-app", "cli_off"),
    ("dds time-per-card off", "datastash time-per-card off", "tpc_off"),
    ("dds logout", "datastash logout", "logout"),
    ("dds log out", "datastash log out", "logout"),
    ("dds functions", "datastash functions", "functions"),
    ("functions dds", "functions datastash", "functions"),
    ("turn off dds self-update", "turn off datastash self-update", "self_update_off"),
    ("dds self-update on", "datastash self-update on", "self_update_on"),
    ("Keep my agents' status and what I tell them to remember in dds", KEEP_PHRASE, "keep"),
    ("turn dds off", "turn datastash off", "here_off"),
    ("dds off here", "datastash off here", "here_off"),
    ("leave web-app off dds", "leave web-app off datastash", "leave"),
    ("put web-app back on dds", "put web-app back on datastash", "back_on"),
    ("add notes to dds", "add notes to datastash", "add_ds"),
    ("dds stats", "datastash stats", "dds_stats"),
    ("show dds stats", "show datastash stats", "dds_stats"),
    ("dds update", "datastash update", "dds_update"),
    ("dds update here only", "datastash update here only", "dds_deliver"),
    ("dds implement", "datastash implement", IMPLEMENT_KIND),
    ("dds off for a day", "datastash off for a day", "dds_ab_off"),
    ("dds on", "datastash on", "dds_ab_on"),
    ("dds back on", "datastash back on", "dds_ab_on"),
    ("dds estimates on", "datastash estimates on", "estimates_on"),
    ("dds estimates off", "datastash estimates off", "estimates_off"),
    ("dds estimate XLI-1", "datastash estimate XLI-1", "estimate_cards"),
    ("dds estimate recalc", "datastash estimate recalc", "estimate_recalc"),
)


def typed_command_kind(text):
    """The handler kind of a whole typed prompt that is one of TYPED_COMMANDS (in either form), else None. Read only:
    the same matchers the prompt hook's handlers use, nothing written. Never raises."""
    try:
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            return None
        if INSTALL_EMAIL_RE.fullmatch(text):
            return "install_email"
        if INSTALL_RE.fullmatch(text):
            return "install"
        if UNINSTALL_RE.fullmatch(text):
            return "uninstall"
        if SYNC_EMAIL_RE.fullmatch(text):
            return "sync_email"
        if SYNC_CODE_RE.fullmatch(text):
            return "sync_code"
        if REMOVE_PROMPT_RE.fullmatch(text):
            return "remove"
        m = FLEET_PROMPT_RE.fullmatch(text)
        if m:
            return "fleet_" + m.group(1).lower()
        m = COMPUTERS_PROMPT_RE.fullmatch(text)
        if m:
            return "computer_remove" if m.group(1).lower().endswith("remove") else "computers"
        if is_main_phrase(text):
            return "main"
        k = ab_kind(text) or est_onoff_kind(text)
        if k:
            return k
        if est_recalc_kind(text):
            return "estimate_recalc"
        if EST_TYPED_RE.fullmatch(text):
            return "estimate_cards"
        c = cli_step_phrase(text)
        if c is not None:
            return c[0]
        u = self_update_phrase(text)
        if u is not None:
            return "self_update_" + u
        if keep_phrase(text):
            return "keep"
        o = onboard_phrase(text)
        if o is not None:
            return o
        ph = status_phrase(text)
        return ph[0] if ph is not None and ph[0] in ("leave", "here_off", "back_on", "add_ds") else None
    except Exception:  # noqa: BLE001
        return None


def run_refusing(fn, args):
    """XLI-668: a command whose call would leave its session's start folder unknown is refused with the fixed line."""
    try:
        return fn(args)
    except NoStartFolder:
        print(NO_START_FOLDER_LINE, file=sys.stderr)
        return 1


def main():
    argv = take_agent_flag(sys.argv[1:])
    cmd = argv[0] if argv else "help"
    args = argv[1:]
    table = command_table()
    if cmd not in table and repeat_word(cmd) is not None:  # XLI-413: repeat / repeats / a small typo of either
        cmd = "repeat"
    if cmd in ("help", "-h", "--help") and args and args[0] in table:  # `datastash help COMMAND`
        print(command_usage(args[0]))
        return 0
    if cmd not in table:
        print(__doc__)
        return 0 if cmd in ("help", "-h", "--help") else 1
    if cmd in ("timer", "timers"):
        if timer_help(args):  # XLI-433: help writes nothing, not even the sign-in record
            print(TIMER_HELP)
            return 0
    elif asks_help(args):  # XLI-435 #6: every other command too: its usage, nothing written or sent
        print(command_usage(cmd))
        return 0
    switch_at_start(cmd, args, argv)  # XLI-506: a newer installed copy runs this instead (between turns), no restart
    if cmd == "version":  # XLI-521: read only: not even the sign-in decision below
        return table[cmd](args)
    try:
        # Decided before anything of this run writes into the plugin's folder (fresh vs updated); the connector's
        # helper waits only briefly on the decision's lock.
        signin_state(wait=SIGNIN_HELPER_WAIT if cmd == "token" else 2)
    except Exception:
        pass
    if not _STOP_SWITCH:
        return run_refusing(table[cmd], args)
    tee = _StopTee(sys.stdout)  # XLI-506 review 1: the Stop hook records a switch only when it ended the turn
    sys.stdout = tee
    try:
        rc = run_refusing(table[cmd], args)
    finally:
        sys.stdout = tee.out
    stop_switch_after(tee.blocked())
    return rc
