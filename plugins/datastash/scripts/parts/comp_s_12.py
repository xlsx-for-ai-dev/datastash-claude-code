def _os_user():
    try:
        import getpass
        return re.sub(r"[^A-Za-z0-9._-]", "", getpass.getuser())[:60] or "user"
    except Exception:  # noqa: BLE001
        return "user"


def _computer():
    return {"device_name": _device_name(), "os": _device_os(), "user": _os_user()}


def _code_req_path(sid):
    return os.path.join(STATE, f"email-code-{sid}.json")


def _step_busy_path(sid):
    return os.path.join(STATE, f"login-step-{sid}.busy")


def _post_json(path, body, tok=None, timeout=30):
    _st, _ct, text = http("POST", path, key=tok, body=body, timeout=timeout)
    got = json.loads(text)
    return got if isinstance(got, dict) else {}


def code_limit_line(e):
    """XLI-488: ONE plain line for datastash's code limit (its 429 slow_down): whose limit, as datastash's own message
    names it, and when to try again, from its Retry-After. None for any other refusal."""
    if not isinstance(e, ApiError) or e.status != 429 or e.body.get("error") != "slow_down":
        return None
    msg = e.body.get("message") if isinstance(e.body.get("message"), str) else ""
    who = re.search(r"\b(for this email|for this computer|from this network|from this computer)\b", msg, re.I)
    secs = e.retry_after if isinstance(e.retry_after, int) and 0 < e.retry_after <= 86400 else None
    if secs is None:
        wait = "a few minutes"
    elif secs <= 60:
        wait = "a minute"
    else:
        mins = -(-secs // 60)
        wait = f"{mins} minutes" if mins < 90 else f"{-(-mins // 60)} hours"
    what = "requests" if re.search(r"\bsign-in requests\b", msg, re.I) else "codes"  # the waiting request's own limit
    return CODE_LIMIT_LINE.format(what=what, whose=" " + who.group(1).lower() if who else "", wait=wait)


def email_sign_in_start(sid, email, here=None, install=False):
    """The person's own typed `datastash sync <email>`: file this computer's own request and ask for one code, bound to
    this session. Lines for the person: XLI-488: "Check your email" only once datastash took the request, else why not
    (the code limit in one line, with when to try again). XLI-530: a computer already signed in goes through
    signin_guard first: no request is filed and no code asked for unless the guard lets it. install (XLI-660): the step
    came from a typed /datastash:install EMAIL: the request carries that, so its code sets the MausBot bots up too."""
    guard = {}
    held = signin_guard(email, here, guard)
    if held is not None:
        return held
    try:
        w = _post_json(EMAIL_WAIT_PATH, dict(_computer(), email=email))
        waiting = w.get("device_code")
        if not isinstance(waiting, str) or not waiting.startswith("dsdc_"):
            return [SIGN_IN_FAILED_LINE]
        s = _post_json(EMAIL_START_PATH, dict(_computer(), email=email, waiting_code=waiting))
    except ApiError as e:
        return [code_limit_line(e) or server_refused(e.body, SIGN_IN_FAILED_LINE)]
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [SIGN_IN_FAILED_LINE]
    dev = s.get("device_code")
    if not isinstance(dev, str) or not dev.startswith("dsdc_"):
        return [SIGN_IN_FAILED_LINE]
    ensure_dirs()
    salt = secrets.token_hex(8)
    req = json.dumps(dict({"device_code": dev, "waiting": waiting, "until": int(time.time()) + EMAIL_CODE_LIFE,
                           "email": {"salt": salt, "h": _email_digest(email, salt)}},
                          **({"switch": "different"} if guard.get("switch") == "different" else {}),
                          **({"install": True} if install else {})))
    write_private(_code_req_path(sid), req)
    write_private(_code_req_computer(), req)  # XLI-530 item 4: a restarted session finishes it with the same code
    open_signin_ask(sid)  # XLI-530 (review ruling 2): the plugin asked this session for the code
    return [_plain_typed(CHECK_EMAIL_LINE)]  # a hook line shows no markdown


def _new_login_same_account(access, old_grant):
    """XLI-530 (review ruling 1): True when the sign-in just picked up (its access token) is on the same account as this
    computer's existing sign-in (its grant id): datastash lists that grant among the new sign-in's own computers, signed
    in. False when it does not; None when that can't be told."""
    try:
        _st, _ct, text = http("GET", COMPUTERS_PATH, key=access, timeout=10)
        got = json.loads(text)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return None
    rows = got.get("computers") if isinstance(got, dict) else None
    if not isinstance(rows, list):
        return None
    short = old_grant.lower()[:8]
    return any(isinstance(c, dict) and c.get("id") == short and c.get("state") == "signed in" for c in rows)


# XLI-530 (review 2, ruling 3): a grant the plugin signed out again whose sign-out did not go through: its refresh token,
# kept until a later session start's background retry signs it out. Review 3 (XPM ruling 2): kept exactly like the
# login's own refresh token and answer key: the OS keychain (service datastash, account PENDING_SIGNOUT_ACCOUNT), else the
# mode-600 file beside the login's own (encrypted by systemd-creds where it works, _key_file_text; the token guard's
# file name covers it); a mode-600 record says where (never a token). Logout and uninstall try them once more and then
# drop them whatever datastash answered (finish_pending_signouts).
PENDING_SIGNOUT_ACCOUNT = "refresh-token-pending"
PENDING_SIGNOUT_MAX = 20
PENDING_SIGNOUT_RE = rf"{REFRESH_RE}(?:,{REFRESH_RE}){{0,{PENDING_SIGNOUT_MAX - 1}}}"


def _pending_signout_file():
    return LOGIN_REFRESH_FILE + ".pending"


def _pending_signout_meta_file():
    return LOGIN_REFRESH_FILE + ".pending.json"


def _signout(refresh):
    """True when datastash signed this grant out, or no longer knows it (refused as invalid); False when not reached."""
    try:
        http("POST", DEVICE_LOGOUT_PATH, body={"refresh_token": refresh}, timeout=10)
        return True
    except ApiError as e:
        return e.status in (400, 401, 403, 404)
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return False
