def outbox_waiting_line(name, n):
    """XLI-408: the person's one short line at session start while kept writes wait."""
    return (f'datastash: {n} write{"" if n == 1 else "s"} from "{name}" waiting on this computer (datastash could not be '
            "reached); sending in order once it answers.")


def outbox_kick(s, cwd=None):
    """Start one background send of the kept writes (session start), when there are any. Never waits."""
    if fcntl is None or not outbox_entries(s):
        return
    try:
        spawn_detached([sys.executable, os.path.abspath(__file__), "outbox-send", _outbox_slug(s)], cwd or HOME)
    except OSError as e:
        log(_outbox_slug(s), f"outbox: background send not started ({type(e).__name__})")


def cmd_outbox_send(args):
    """Internal (started at session start, detached): send the kept writes of one agent (or the person's)."""
    if len(args) != 1 or not (re.fullmatch(r"[a-z0-9\-]{1,64}", args[0]) or args[0] == PERSON_SLUG):
        return 1
    outbox_send(args[0])
    return 0


def outbox_sender(s, live, stop=None):
    """The listener's background send: every OUTBOX_EVERY seconds, while it polls with a key, the kept writes go out."""
    stop = stop or threading.Event()
    while not _hello_wait(stop, OUTBOX_EVERY * random.uniform(0.8, 1.2)):
        try:  # XLI-448: a mark a failed helper left on a signed-in computer is gone before the next session starts
            clear_connector_auth_mark()
        except Exception:  # noqa: BLE001
            pass
        if live.get("key") is None or not outbox_entries(s):
            continue
        try:
            r = outbox_send(s)
            if r["sent"]:
                log(_outbox_slug(s), f"outbox: {r['sent']} kept write(s) sent in the background; {r['left']} left")
        except Exception as e:  # noqa: BLE001 — the listener's own work goes on whatever this hits
            log(_outbox_slug(s), f"outbox: background send stopped ({type(e).__name__})")


def start_outbox_sender(agent, live, stop=None):
    if fcntl is None:
        return None
    t = threading.Thread(target=outbox_sender, args=(agent["slug"], live, stop), daemon=True)
    t.start()
    return t


def outbox_call(s, key, method, path, body, folder=None):
    """One write as the caller, kept when datastash can't be reached. Prints the answer framed as data (or the saved line)
    and answers the exit code. A write behind kept ones waits its turn: it joins the end of the line, and the line is
    sent now if datastash answers."""
    for line in outbox_take_refused(s):
        print(line, file=sys.stderr)
    body = replay_safe(path, body)
    if outbox_entries(s):
        try:
            _place, n = outbox_put(s, method, path, body, "behind kept writes", folder=folder)
        except OSError as e:
            die(f"datastash can't be reached and this write could not be kept on this computer ({type(e).__name__})")
        r = outbox_send(s, want={n})
        if n in r["answers"]:
            st, text = r["answers"][n]
            print(framed(method, path, st, text))
            return 0 if 200 <= st < 300 else 1
        waiting = r["left"]
        print(f"{OUTBOX_SAVED} ({'another session is sending the kept writes now' if r['busy'] else 'datastash cannot be reached right now: ' + str(r['why'] or 'no answer')}; "
              f"kept on this computer in order with {waiting - 1} earlier write(s), and sent once).")
        return 0
    try:
        status, _ctype, text = http(method, path, key=key, body=body, timeout=60)
        print(framed(method, path, status, text))
        return 0
    except ApiError as e:
        why = unreachable(e)
        if why is None:
            print(framed(method, path, e.status, json.dumps({"http_status": e.status, **e.body})))
            return 1
    except (urllib.error.URLError, httpclient.HTTPException, OSError) as e:
        why = unreachable(e)
    try:
        place, _n = outbox_put(s, method, path, body, why, folder=folder)
    except OSError as e:
        die(f"datastash can't be reached ({why}) and this write could not be kept on this computer ({type(e).__name__})")
    print(f"{OUTBOX_SAVED} (datastash cannot be reached right now: {why}; kept on this computer"
          + (f" in order behind {place - 1} earlier write(s)" if place > 1 else "") + ", and sent once).")
    return 0


API_USAGE = ("usage: datastash api [--folder PATH] METHOD /api/v1/agent/... [JSON_BODY | - | @FILE] (- reads the body from stdin, "
             "@FILE from a file: use one of them for a big body, never a long argument)")


def api_body(arg):
    """XLI-385 item 5: the JSON body of datastash api: given inline, from stdin ("-") or from a file ("@FILE"). A big
    write never rides on the command line (Linux holds one argument to about 128 KB)."""
    if arg == "-":
        raw = sys.stdin.read()
    elif arg.startswith("@"):
        try:
            with open(os.path.expanduser(arg[1:]), "r", encoding="utf-8") as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError) as e:
            die(f"could not read the body file {arg[1:]!r} ({type(e).__name__})")
    else:
        raw = arg
    try:
        return json.loads(raw)
    except ValueError:
        die("JSON_BODY is not valid JSON")
