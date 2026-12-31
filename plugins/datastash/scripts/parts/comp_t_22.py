def cmd_remember(args):
    """`datastash remember FACT`: one fact for every agent, in the Team tab, with this agent and today's date."""
    fact = " ".join(a for a in args if a != "--").strip()
    if not fact:
        die(REMEMBER_USAGE)
    agent, here = _agent_here([])
    if agent is None:
        try:  # XLI-616: this folder's agent on the computer's sign-in (its workbook from one call), as setup-row does
            agent = dds_folder_agent(here)
        except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
            die("datastash can't tell this folder's agent workbook right now; the fact was not saved. Try again shortly.")
    if agent is None or is_person(agent):
        die("datastash: no agent here, so nothing was saved. Run it in a folder whose agent is set up.")
    key = dds_key(agent)  # a keyed agent's own key; a folder agent's computer sign-in with its folder
    if not key:
        die("datastash: this agent has no key here, so nothing was saved.")
    row = {"fact": fact, "source": agent["name"], "date": time.strftime("%Y-%m-%d", time.localtime())}
    try:
        api_json("POST", ROWS_PATH, key, body={"workbook_id": agent["workbook_id"], "tab": TEAM_TAB, "row": row})
    except ApiError as e:
        die(f"datastash: the fact was not saved (HTTP {e.status} {_code(e)}).")
    except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError):
        die("datastash can't be reached right now; the fact was not saved. Try again shortly.")
    print(f"datastash: remembered for every agent (Team tab): {_clean(fact, 300)}")
    return 0


def take_agent_flag(argv):
    """1.0.18 real e2e: `datastash --agent NAME COMMAND ...` runs COMMAND as NAME, exactly as $DATASTASH_AGENT=NAME did,
    so every command the plugin gives the model starts with the datastash command itself and stays inside the one
    allow rule (Bash(datastash:*)): an env prefix in front of it made Claude Code ask the person. Only before the
    command, so no command's own words (message text, a JSON body) are ever read as the flag. Returns the rest."""
    if not argv or not (argv[0] == "--agent" or argv[0].startswith("--agent=")):
        return argv
    if argv[0] == "--agent":
        name, rest = (argv[1] if len(argv) > 1 else ""), argv[2:]
    else:
        name, rest = argv[0].split("=", 1)[1], argv[1:]
    if not name.strip() or name.startswith("-"):
        die("usage: datastash --agent NAME COMMAND [ARGS...]")
    os.environ["DATASTASH_AGENT"] = name.strip()
    return rest


HELP_WORDS = ("-h", "--help")
# XLI-435 #6: the commands whose own usage line is a constant; the rest answer with their entries of the help text
OWN_USAGE = {"api": "API_USAGE", "share": "SHARE_USAGE", "repeat": "REPEAT_USAGE", "fingerprint": "FP_USAGE",
             "ci-report": "CI_USAGE", "eval-report": "EV_USAGE", "xlsx-test": "XT_USAGE", "time-per-card": "TPC_USAGE",
             "heartbeat": "STEP_USAGE", "estimate": "EST_USAGE", "remember": "REMEMBER_USAGE", "timer": "TIMER_HELP",
             "dds": "DDS_HELP", "jobs": "JOBS_USAGE"}
HELP_SAME = {"repeats": "repeat", "estimates": "estimate", "timers": "timer", "unfilter": "filter", "disallow": "allow"}
HOOK_COMMANDS = ("check", "listen", "end", "prompt", "agent-tool", "answer-check", "status-check", "map-refresh", "status-send",
                 "chat-save", "filemap-work", "step-facts")


def asks_help(args):
    """XLI-435 #6: True when a command's own words ask for help (-h or --help) before any `--`; words after `--` are
    data (a fact, a prompt), never a help word. Answered before anything runs: no write, no call, exit 0."""
    for a in args:
        if a == "--":
            return False
        if a in HELP_WORDS:
            return True
    return False


def command_usage(cmd):
    """The usage of one command: its own usage line, else its entries of the help text (`datastash --help`)."""
    cmd = HELP_SAME.get(cmd, cmd)
    own = OWN_USAGE.get(cmd)
    if own and isinstance(globals().get(own), str):
        return globals()[own]
    entries, cur = [], None
    for line in (__doc__ or "").splitlines():
        m = re.match(r"  (\S+)", line)
        if m and not line.startswith("   "):
            cur = None
            if re.sub(r"\[.*?\]", "", m.group(1)) == cmd:
                cur = [line.rstrip()]
                entries.append(cur)
        elif cur is not None and line.startswith("   "):
            cur.append(line.rstrip())
        else:
            cur = None
    if entries:
        return "usage:\n" + "\n".join("\n".join(["  datastash " + e[0].strip()] + e[1:]) for e in entries)
    if cmd in HOOK_COMMANDS or cmd == "time-per-card":
        return f"datastash {cmd}: a hook entry point, run by Claude Code or by the plugin itself, not by hand."
    return f"datastash {cmd}: see datastash --help"
