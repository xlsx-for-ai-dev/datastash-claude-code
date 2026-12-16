def login_typed_sync():
    """x-live #531: the typed email and code sign-in IS the person's typed datastash sync. The same here: keeping, sync,
    timers and session saving on, unless the person chose otherwise on this computer before."""
    try:
        if keep_state() is None:
            record_keep_all(True, "typed")
        if keep_state() != "yes":
            return
        record_sync_on()
        if timers_choice() is None:
            set_timers(True, "sync")
        if sessions_on() is None:
            record_sessions(True)
    except OSError:
        pass


def email_sign_in_code(sid, code, name, here):
    """The person's own typed `datastash sync <code>`: send it with THIS session's code request, pick this computer's
    login up, then set this folder's agent up on it. Lines for the person."""
    req = _open_code_req(sid)  # XLI-530 item 4: this session's request, else this computer's
    if req is None:
        return [NO_CODE_ASKED_LINE]
    if req.get("switch") == "different" and login_present() and _answer_meta() is not None \
            and _grant_listed() is None:
        # XLI-530 (review 2, ruling 3): the switch's check can't run just now: the code is not sent, so the same code
        # typed again (bare, within the ask, or as dds sync CODE) still switches
        open_signin_ask(sid)
        return [SWITCH_RETRY_LINE]
    try:
        _post_json(EMAIL_CODE_PATH, {"device_code": req["device_code"], "code": code})
    except ApiError as e:
        if e.body.get("error") == "invalid_code" or e.status in (400, 401, 403):
            return [BAD_CODE_LINE]
        return [server_refused(e.body, SIGN_IN_FAILED_LINE)]
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [SIGN_IN_FAILED_LINE]
    _drop(_code_req_path(sid))
    _drop(_code_req_computer())
    got = _pick_up_login(req["waiting"], req.get("email"), req.get("switch"))
    if got in (True, "same"):
        try:  # XLI-850: the typed code unlocked this computer's login (x-live #531: the code is the typed sync)
            heal_unlocked(here, sid)
        except Exception:  # noqa: BLE001  never in the way of the sign-in's lines
            pass
    if got == "same":  # XLI-530 (review ruling 1): already signed in to this account: nothing changed
        return [f"{_guard_head(here)} {ALREADY_SAME_TAIL}"]
    if got == "kept":  # XLI-530 (review 2, ruling 2): can't tell, or not a switch the person asked for: kept
        return [f"{_guard_head(here)} {KEPT_TAIL}"]
    if not got:
        return [SIGN_IN_FAILED_LINE]
    login_typed_sync()
    clear_connector_auth_mark(True)  # XLI-434: new and resumed sessions connect with this login, no /mcp step
    return [signed_in_block(sid, name, here)]


def signed_in_block(sid, name, here):
    """XLI-530 item 2: the one success block after an accepted code: signed in, this computer, this folder's agent, and
    nothing more to do (the connector's tools at the next session, in one line), then the onboarding lines. An agent set
    up that did not finish says so in its own line under the block; the sign-in itself stands."""
    lines = [SIGNED_IN_HEAD, SIGNED_IN_COMPUTER.format(computer=_device_name())]
    if not name:
        lines.append(SIGNED_IN_NO_AGENT)
        return "\n".join(lines + [NEXT_SESSION_LINE])
    if computer_cred():  # XLI-556: this folder's agent is datastash's folder agent; nothing registered or keyed here
        fk = folder_key(here) if isinstance(here, str) and here else None
        lines.append(SIGNED_IN_AGENT.format(agent=agent_label(dict(computer_agent(here), name=os.path.basename(fk) or name)) if fk else name))
        dds = dds_auto_at_sync(sid, here)  # XLI-635: the typed sync implements DDS for this folder's agent
        return "\n".join(lines + ([dds] if dds else []) + [NEXT_SESSION_LINE] + onboard_lines(sid))
    line = login_install(name, here)
    if not _login_done(line):
        return "\n".join(lines + [line, NEXT_SESSION_LINE])
    try:
        a = agent_for(os.path.realpath(here))
    except Exception:  # noqa: BLE001
        a = None
    lines.append(SIGNED_IN_AGENT.format(agent=disp(a["name"]) if isinstance(a, dict) and a.get("name") else name))
    return "\n".join(lines + [NEXT_SESSION_LINE] + onboard_lines(sid))


class _FolderSetupLock:
    """XLI-493: one setup of a folder's agent at a time on this computer (the session start's background setup and the
    person's typed /datastash:install in the same folder). None where there is no file locking."""

    def __init__(self, here):
        h = hashlib.sha256(os.path.realpath(here).encode()).hexdigest()[:16]
        self.path = os.path.join(STATE, f"setup-{h}.lock")

    def __enter__(self):
        """True when this setup holds the folder; False after FOLDER_SETUP_WAIT seconds of another setup holding it."""
        ensure_dirs()
        self.fd = None
        if fcntl is None:
            return True
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        end = time.time() + FOLDER_SETUP_WAIT
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except OSError:
                if time.time() >= end:
                    os.close(self.fd)
                    self.fd = None
                    return False
                time.sleep(0.25)

    def __exit__(self, *a):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)


FOLDER_SETUP_WAIT = 60  # XLI-493 review L1: the longest a setup waits for another setup of the same folder
