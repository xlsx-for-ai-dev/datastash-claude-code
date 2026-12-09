# Hello (S2: POST /api/v1/agent/hello {workbook_id, blocked?: [cause, ...]}, on the agent's own key) on EVERY listener
# start, from plain code: the person's status shows an allowed agent that never said hello as "not listening". A failed
# hello is tried again with a growing wait until it gets through or the listener ends. The hello carries the cause codes
# found in this developer's own setup (S2's fixed set, never any text); the answer is logged as codes only. A waiting
# or refused answer ends the tries (the listener's own poll handles those). Hello approves, mints and redeems nothing.
BLOCKED_CAUSES = ("permissions_denied_bash", "hook_disabled", "network_blocked", "listener_stopped", "unknown")
HELLO_RETRY_START = float(os.environ.get("DATASTASH_HELLO_RETRY_SECONDS", "15"))
HELLO_RETRY_MAX = 900
HELLO_NOT_FOUND_SECONDS = 1800  # the route is not on the server (an older datastash): look again much later
HELLO_NETWORK_NOTICE_AFTER = 3  # failed tries in a row with no answer at all before the person is told
HELLO_RECHECK_SECONDS = 300  # the listener looks at this computer's setup again this often; a change says hello again
DATASTASH_FIX_RULE = "Bash(datastash:*)"
_DATASTASH_TRIES = ("datastash", "datastash api GET /api/v1/agent/inbox", "datastash status")


def denies_datastash(rule):
    """True when a Claude Code permission rule (as in "permissions" > "deny") stops the datastash command."""
    if not isinstance(rule, str):
        return False
    m = re.fullmatch(r"\s*Bash\s*(?:\((.*)\))?\s*", rule)
    if m is None:
        return False
    pat = (m.group(1) if m.group(1) is not None else "*").strip()
    if pat.endswith(":*"):
        pat = pat[:-2] + "*"
    if not pat:
        return False
    import fnmatch
    return any(fnmatch.fnmatchcase(c, pat) for c in _DATASTASH_TRIES)


def blocked_text(cause, where=None, rule=None, cmd=None, why=None):
    """The developer's notice for a cause on this computer: what it stops, then the fix ready to copy (shown, never run)."""
    if cause == "permissions_denied_bash":
        return (f'{NOTICE}: your Claude Code permission settings deny the datastash command ("{disp(rule)}" under '
                f'"permissions" > "deny" in {_tilde(where)}), so your agents here can\'t read their inbox when a message '
                f'wakes them. To fix it, remove that line from "deny" and add this line under "permissions" > "allow" '
                f'in {_tilde(where)}: "{DATASTASH_FIX_RULE}"')
    if cause == "hook_disabled" and cmd:
        return (f"{NOTICE}: the datastash plugin is turned off in {_tilde(where)}, so your agents here don't wake on "
                f"messages. To fix it, run this in a terminal: {cmd} (then restart Claude Code)")
    if cause == "hook_disabled":
        return (f'{NOTICE}: "disableAllHooks": true in {_tilde(where)} turns off the datastash plugin\'s hooks, so your '
                "agents here don't wake on messages. To fix it, remove that line (or set it to false) in "
                f"{_tilde(where)}, then restart Claude Code.")
    if cause == "network_blocked":
        return (f"{NOTICE}: this computer can't reach https://getdatastash.com ({disp(why or 'no answer')}), so your agents "
                "here get no messages. To check, run this in a terminal: "
                "curl -sS -o /dev/null -w '%{http_code}\\n' https://getdatastash.com/ . To fix it, allow HTTPS to "
                "getdatastash.com in your firewall or proxy (set HTTPS_PROXY if your network needs one).")
    return f"{NOTICE}: something on this computer stops datastash. To check, run this in a terminal: datastash doctor"


def _blocked_key(cause, *parts):
    tail = hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:12] if parts else ""
    return f"blocked:{cause}" + (f":{tail}" if tail else "")


def blocking_findings(project, in_hook=True):
    """What in this developer's own Claude Code settings stops datastash: [{cause, key, text}]. Settings files only
    (never a prompt or a tool's input). in_hook: a plugin hook is running right now, so the hooks are plainly on here."""
    out = []
    try:
        files = _settings_files(project)
    except Exception:  # noqa: BLE001
        files = []
    for f in files:
        data = read_json(f, {})
        if not isinstance(data, dict):
            continue
        perms = data.get("permissions")
        deny = perms.get("deny") if isinstance(perms, dict) else None
        for rule in deny if isinstance(deny, list) else []:
            if denies_datastash(rule):
                out.append({"cause": "permissions_denied_bash", "key": _blocked_key("permissions_denied_bash", f, rule),
                            "text": blocked_text("permissions_denied_bash", where=f, rule=rule)})
        if not in_hook and data.get("disableAllHooks") is True:
            out.append({"cause": "hook_disabled", "key": _blocked_key("hook_disabled", f),
                        "text": blocked_text("hook_disabled", where=f)})
    if not in_hook:
        try:
            val, where, pid, scope = _plugin_enabled(project, full=True)
        except Exception:  # noqa: BLE001
            val = None
        if val is False:
            cmd = f"claude plugin enable {_q(pid)}" + ("" if scope == "user" else f" --scope {scope}")
            out.append({"cause": "hook_disabled", "key": _blocked_key("hook_disabled", where, pid),
                        "text": blocked_text("hook_disabled", where=where, cmd=cmd)})
    return out


def hello_causes(project, in_hook=True):
    return sorted({f["cause"] for f in blocking_findings(project, in_hook)})


def blocked_notices(project, in_hook=True):
    """The setup causes not told yet, now told (each once until it is fixed); fixed ones are cleared so they are told
    again if they come back. The network cause is raised and cleared by the hello itself."""
    found = blocking_findings(project, in_hook)
    for f in found:
        raise_notice(f["key"], f["text"])
    keys = {f["key"] for f in found}
    gone = [k for k in _read_notices() if k.startswith("blocked:") and k != "blocked:network_blocked" and k not in keys
            and (in_hook is False or not k.startswith("blocked:hook_disabled"))]
    clear_notices(gone)
    return take_notices(sorted(keys) + ["blocked:network_blocked"])


def _hello_wait(event, seconds):
    """Wait (the listener's stop event cuts it short); True when the listener ended."""
    return event.wait(seconds)


def _net_why(e):
    r = getattr(e, "reason", None)
    return re.sub(r"[^A-Za-z0-9 _.:\-]", "", str(r if r is not None else type(e).__name__))[:80] or "no answer"


def send_hello(agent, key, causes=()):
    """One hello: (outcome, wait). outcome: ok, blocked, waiting, refused, missing (no such route yet), retry, network."""
    s = agent["slug"]
    body = {"workbook_id": agent["workbook_id"]}
    causes = [c for c in causes if c in BLOCKED_CAUSES] if shares_from(agent) else []  # private: the causes stay here
    if causes:
        body["blocked"] = list(causes)
    try:
        r = api_json("POST", AGENT_HELLO_PATH, key, body=body, timeout=20)
    except ApiError as e:
        code = _code(e)
        log(s, f"hello: HTTP {e.status} {code}")
        if e.status == 403 and code == AGENT_WAITING:
            return "waiting", None
        if e.status == 401 or code in ("agent_switched_off", "agent_removed"):
            return "refused", None  # agent_removed (410): the listener's poll cleans up (XLI-390 P1)
        if e.status == 404:
            return "missing", None
        return "retry", e.retry_after if e.status == 429 else None
    except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError) as e:
        log(s, f"hello: network_blocked ({type(e).__name__})")
        return "network", _net_why(e)
    r = r if isinstance(r, dict) else {}
    note_private(r, agent.get("agent_id") or r.get("agent_id"), s)  # XLI-328 card 3
    got = [c for c in (r.get("causes") if isinstance(r.get("causes"), list) else []) if c in BLOCKED_CAUSES]
    result = "hello_blocked" if r.get("result") == "hello_blocked" else "hello_ok"
    log(s, f"hello: {result}" + (" " + ",".join(got) if got else ""))
    return ("blocked" if result == "hello_blocked" else "ok"), None


def hello_until_done(agent, get_key, get_causes, stop):
    """Say hello until it gets through (ok or blocked), datastash says the agent waits or its key is refused, or the
    listener ends (stopped). A failed try waits HELLO_RETRY_START, then twice as long each time, at most HELLO_RETRY_MAX
    (a 429: what the server says). Several tries in a row with no answer at all tell the person once (network)."""
    delay, no_answer = HELLO_RETRY_START, 0
    while True:
        key = get_key()  # the first try goes even when the listener ended right after it started
        if not key:
            return "stopped"
        try:
            causes = get_causes()
        except Exception:  # noqa: BLE001 (a settings read that failed is no cause)
            causes = []
        out, extra = send_hello(agent, key, causes)
        if out in ("ok", "blocked"):
            clear_notices(["blocked:network_blocked"])
            return out
        if out in ("waiting", "refused"):
            return out
        if out == "network":
            no_answer += 1
            if no_answer == HELLO_NETWORK_NOTICE_AFTER:
                raise_notice("blocked:network_blocked", blocked_text("network_blocked", why=extra))
        else:
            no_answer = 0
        if out == "retry" and isinstance(extra, (int, float)) and extra > 0:
            wait = float(extra)
        elif out == "missing":
            wait = max(delay, HELLO_NOT_FOUND_SECONDS)
        else:
            wait = delay * random.uniform(0.8, 1.2)
            delay = min(delay * 2, HELLO_RETRY_MAX)
        log(agent["slug"], f"hello: retry in {int(wait)}s")
        if _hello_wait(stop, wait):
            return "stopped"


class HelloDue:
    """The listen loop tells the hello thread when to say hello: due(key) once the key has just worked (each listener
    start, and each time it goes on after a park), never before, so a refused key is never sent anywhere."""

    def __init__(self):
        self.kick = threading.Event()
        self.lock = threading.Lock()
        self.key = None

    def due(self, key):
        with self.lock:
            self.key = key
        self.kick.set()

    def take(self):
        with self.lock:
            k, self.key = self.key, None
        return k


def _hello_loop(agent, project, live, stop, due, in_hook):
    """The listener's hello: each time due() names a key that just worked, and again when this computer's setup changes
    (the causes it reports). A due hello is sent even when the listener ends right after. Every error is caught: hello
    never stops the listener."""
    sent = None
    while True:
        try:
            fired = due.kick.wait(HELLO_RECHECK_SECONDS)
            due.kick.clear()
            first = due.take() if fired else None
            if first is None:
                if stop.is_set():
                    return
                if sent is None or not live.get("key") or hello_causes(project, in_hook) == sent:
                    continue
            causes = hello_causes(project, in_hook)
            pending = [first]

            def key():
                k = pending[0] or live.get("key")
                pending[0] = None
                return k
            out = hello_until_done(agent, key, lambda: causes, stop)
            if out in ("ok", "blocked"):
                sent = causes
            if stop.is_set() and due.key is None:
                return
        except Exception:  # noqa: BLE001
            if _hello_wait(stop, HELLO_RECHECK_SECONDS):
                return


def start_hello(agent, project, live, stop, in_hook=True):
    """The hello thread; returns its HelloDue (None when no thread could start)."""
    due = HelloDue()
    try:
        threading.Thread(target=_hello_loop, args=(agent, project, live, stop, due, in_hook), daemon=True,
                         name="datastash-hello").start()
    except Exception:  # noqa: BLE001
        return None
    return due
