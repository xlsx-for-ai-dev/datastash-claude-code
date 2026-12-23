def login_step_verify(rec, pending=None):
    """The checker for the card 1 steps: acts only on the person's own typed entry (the slash command's form too), once
    and while fresh; the result lines go to the session's outcome (the Stop hook shows them)."""
    sid = rec["sid"]
    busy = _step_busy_path(sid)
    first = time.time()  # XLI-435 (1.0.30 review): the busy mark keeps this first time while it stays up
    try:
        write_private(busy, json.dumps({"at": first}))
    except OSError:
        return 0
    finally:
        if pending:
            _drop(pending)  # the busy mark is up first, so the Stop hook never sees a gap
    try:
        deadline, entry = time.time() + VERIFY_WAIT, None
        # XLI-430: a sign-in line typed while a tool call runs is written only once that call ends: keep looking (quietly,
        # with no busy mark, so no Stop hook waits on it) while the code it asks for or sends could still be used
        late = rec["kind"] in LOGIN_STEP_KINDS[:2] and rec.get("midturn") is True
        last = rec["at"] + EMAIL_CODE_LIFE if late else deadline
        while time.time() < last:
            if rec["kind"] in ("login_install", "login_uninstall", "install_email", "mausbot_setup"):
                entry = _typed_entry(rec)  # the slash command's own entry too
                if rec["kind"] == "install_email" and _marked_not_typed(entry):
                    entry = "not person"  # XLI-470: the same not-typed marks the typed `datastash sync <email>` refuses
            else:
                found = find_typed(rec["tp"], rec["pid"], rec["prompt"], at=rec.get("at"),
                                   desktop=rec.get("desktop") is True, midturn=rec.get("midturn") is True) \
                    if os.path.exists(rec["tp"]) and _transcript_ok(rec["tp"], sid) else None
                entry = found[0] if isinstance(found, tuple) else found
            if entry is not None:
                break
            if time.time() >= deadline:
                _drop(busy)
                time.sleep(1)
            else:
                time.sleep(0.2)
        if entry is None:
            log("status", f"verify: no typed entry for {rec['kind']}")
            add_outcome(sid, NOT_CONFIRMED_LINE)  # XLI-530 item 2: a fixed line, never nothing
            return 0
        # the same step: a Stop hook already waiting on it keeps waiting (a new time would read as a step handed over
        # while it ran); only a mark taken down meanwhile (the late look, XLI-430) goes up with the time now
        write_private(busy, json.dumps({"at": first if os.path.exists(busy) else time.time()}))
        if entry == "not person":
            add_outcome(sid, NOT_PERSON_LINE)
            return 0
        t = _when(entry.get("timestamp")) if isinstance(entry, dict) else None
        used = read_json(_typed_used_path(sid), {}).get("ids")
        used = used if isinstance(used, list) else []
        own = typed_id(entry) if isinstance(entry, dict) else None
        own = own or rec["pid"]  # XLI-430: the entry's own id (a busy session's hook has the running turn's id)
        if t is None or not (-60 <= t - rec["at"] <= TYPED_FRESH) or own in used:
            log("status", f"verify: no fresh typed entry for {rec['kind']}")
            return 0
        write_private(_typed_used_path(sid), json.dumps({"ids": (used + [own])[-50:]}))
        # XLI-495: the person's sign-in or install turn ends with the plugin's lines, never a status reminder. XLI-489
        # (495 review L1): marked only now, once the person's own typed line is found (the Stop hook waits for this step)
        write_private(_turn_path(sid, ".cmd"), "1")
        data = rec.get("data") or {}
        if rec["kind"] in ("sync_email", "install_email"):
            lines = email_sign_in_start(sid, data.get("email"), data.get("here"), install=rec["kind"] == "install_email")
        elif rec["kind"] == "sync_code":
            req = _open_code_req(sid)
            lines = email_sign_in_code(sid, data.get("code"), data.get("name"), data.get("here"))
            # XLI-660: the typed code that completes a typed /datastash:install EMAIL (its request carries the mark) sets
            # the MausBot bots up here, once the code was taken (the request spent) and this computer is signed in
            if isinstance(req, dict) and req.get("install") is True and _open_code_req(sid) is None \
                    and computer_cred() and SIGN_IN_FAILED_LINE not in lines:
                lines = lines + mausbot_setup()
        elif rec["kind"] == "mausbot_setup":  # XLI-660: the person's typed install, found typed
            lines = mausbot_setup() if computer_cred() else []
        elif rec["kind"] == "login_sync":
            lines = login_sync(sid, data.get("here"), {"pid": rec["pid"], "prompt": rec["prompt"],
                                                       "typed_at": int(t * 1000)}, data.get("folder") is True)
        elif rec["kind"] == "login_install":
            line = login_install(data.get("name"), data.get("here"), typed={  # XLI-577: the typed install's note
                "sid": sid, "pid": rec["pid"], "prompt": rec["prompt"], "typed_at": int(t * 1000)})
            lines = [with_onboarding(line, sid) if _login_done(line) else line]  # XLI-492: the onboarding after Done
        elif rec["kind"] in FLEET_STEP_KINDS:
            lines = fleet_step(rec, rec["kind"], int(t * 1000))
        elif rec["kind"] in COMPUTER_STEP_KINDS:
            lines = computer_step(rec, rec["kind"], int(t * 1000))
        elif rec["kind"] == "uninstall_all":
            lines = uninstall_all_step(rec, int(t * 1000))  # XLI-511: everything goes, on datastash and here
        elif rec["kind"] == "agent_remove":
            lines = agent_remove_step(rec, int(t * 1000))  # XLI-511: one agent out
        elif rec["kind"] == "agent_move":
            lines = agent_move_step(rec, int(t * 1000))  # XLI-1303b: one agent moves here
        elif rec["kind"] == "account_delete":
            lines = account_delete_step(rec, int(t * 1000))  # XLI-987: the account goes, on the person's typed proof
        elif rec["kind"] == "login_vis":  # XLI-577: make NAME private|public, signed for this folder's agent
            lines = login_visibility(sid, data, {"pid": rec["pid"], "prompt": rec["prompt"], "typed_at": int(t * 1000)})
        elif rec["kind"] in ("dds_main", "dds_name", "dds_vis"):  # XLI-579
            lines = folder_typed_step(sid, rec["kind"], data, {"pid": rec["pid"], "prompt": rec["prompt"],
                                                               "typed_at": int(t * 1000)})
        else:
            lines = login_uninstall(sid, int(t * 1000))
            try:  # XLI-509 D7: the uninstall pick's list or result reaches the model too (only these lines, r2 H1)
                if rec["kind"] == "login_uninstall":
                    remember_pick(sid, "\n".join(x for x in lines if isinstance(x, str)))
            except Exception:  # noqa: BLE001
                pass
        if rec["kind"] not in ("sync_email", "install_email"):
            # XLI-488: a "Check your email" still waiting (shown at a later tool call, or after a slow request) is out
            # of date once a later sign-in step has its result: never shown next to that result
            drop_outcome(sid, _plain_typed(CHECK_EMAIL_LINE))
        for line in lines:
            add_outcome(sid, line)
        if lines and not os.path.exists(_outcome_path(sid)):
            _gone_outcome(sid, lines)  # an uninstall that took the plugin's last folder with it: its line still shows
    except Exception as e:  # noqa: BLE001  never a traceback: one plain line
        log("status", f"login step: {type(e).__name__}")
        add_outcome(sid, INSTALL_FAILED_LINE if rec["kind"] in ("login_install", "mausbot_setup") else SIGN_IN_FAILED_LINE)
    finally:
        _drop(busy)
    return 0


def _gone_outcome_path(sid):
    return os.path.join(tempfile.gettempdir(), f"datastash-{os.getuid() if hasattr(os, 'getuid') else 0}-{sid}.outcome")


def _gone_outcome(sid, lines):
    """The result lines of a step whose uninstall removed the plugin's own folder (nothing secret: names only), kept in
    one fixed file of this user's (mode 600) until the Stop hook shows them."""
    try:
        fd = os.open(_gone_outcome_path(sid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"lines": lines[-10:]}))
    except OSError:
        pass


def take_gone_outcome(sid):
    p = _gone_outcome_path(sid)
    try:
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode) or (hasattr(os, "getuid") and st.st_uid != os.getuid()):
            return []
    except OSError:
        return []
    rec = read_json(p, {})
    _drop(p)
    return [x for x in (rec.get("lines") or []) if isinstance(x, str)]


def login_step_wait(sid, limit=LOGIN_STEP_WAIT):
    """The Stop hook: wait (a few seconds at most) for this session's own sign-in or install step to finish, so its line
    shows at the end of the same turn."""
    start = time.time()
    end = start + limit
    while time.time() < end:
        try:
            # XLI-427: only a step handed over before this wait began; a line typed while this hook runs (Claude Code
            # writes it only after the hook ends) shows at its own turn's end, so it never holds this one up
            busy = read_json(_step_busy_path(sid), None) if os.path.exists(_step_busy_path(sid)) else None
            busy = busy is not None and not (isinstance(busy, dict) and isinstance(busy.get("at"), (int, float))
                                             and busy["at"] >= start)
            if not (busy or _checks_pending(sid, LOGIN_STEP_KINDS, before=start)):
                return
        except OSError:
            return  # the plugin's folder is gone (an uninstall): nothing more to wait for
        time.sleep(0.2)
    return "timeout"  # XLI-530: the step is still running
