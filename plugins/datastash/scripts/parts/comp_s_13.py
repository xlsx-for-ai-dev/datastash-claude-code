def _drop_new_grant(refresh):
    """Signs the grant just picked up out again at datastash (its own refresh token); this computer keeps its sign-in.
    XLI-530 (review 2, ruling 3): a sign-out that did not go through is kept and tried again at the next session start."""
    if not _signout(refresh):
        try:
            _keep_pending_signouts(_pending_signouts() + [refresh])
        except OSError:
            pass


def retry_pending_signouts():
    """SessionStart (in the background thread): signs out the grants a failed sign-out left; each stays until it goes."""
    left = _pending_signouts()
    if not left:
        return
    _keep_pending_signouts([r for r in left if not _signout(r)])


def _pick_up_login(waiting, email=None, switch=None):
    """This computer's own grant, once its code was right: a few quick polls of its own request. True when saved.
    XLI-530: email is the request's salted digest of the email it was asked for (kept for signin_guard). "same" when
    this computer was already signed in to that same account (review ruling 1: a sign-in typed again on a datastash that
    could not say so beforehand): the existing sign-in is kept, its agents stay attached, and the new grant is signed
    out again; nothing is saved. "kept" (review 2, XPM ruling 2) on a computer already signed in, unless the person
    answered the switch question for an email known to be different (switch) and datastash does not show the new sign-in
    as the same account: the existing sign-in is kept and the new one signed out; nothing is saved."""
    for _ in range(6):
        try:
            # XLI-556: the computer's earlier sign-in goes with it, so datastash keeps one sign-in per computer
            got = _post_json(DEVICE_TOKEN_PATH, with_previous({"device_code": waiting}))
        except ApiError as e:
            if e.body.get("error") in ("authorization_pending", "slow_down"):
                time.sleep(1)
                continue
            return False
        except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
            time.sleep(1)
            continue
        rt, at = got.get("refresh_token"), got.get("access_token")
        if not (isinstance(rt, str) and re.fullmatch(REFRESH_RE, rt) and isinstance(at, str) and re.fullmatch(ACCESS_RE, at)):
            return False
        old = _answer_meta() if login_present() else None
        if old is not None and isinstance(got.get("grant_id"), str) and got["grant_id"].lower() == old["grant_id"]:
            # XLI-556: datastash gave this computer's own sign-in new tokens in place (the same account and computer):
            # the earlier tokens stopped, so the new ones are kept. Its agents stay.
            with _login_lock():
                _save_login(rt, at, got.get("expires_in"), got.get("answer_key"), got.get("grant_id"), computer=True)
            rt = at = None
            _change_signin(SIGNIN_DEVICE, "email sign-in")
            return "same"
        if login_present():  # XLI-530 (review ruling 1): never a second sign-in record of one account here
            old = _answer_meta()
            same = None
            for _try in range(2 if old is not None else 0):
                same = _new_login_same_account(at, old["grant_id"])
                if same is not None:
                    break
            if old is None and switch == "different":
                same = False  # an email known to be different, and no grant here to compare: the switch asked for
            if same is not False or switch != "different":
                _drop_new_grant(rt)
                rt = at = None
                return "same" if same else "kept"
        with _login_lock():
            _save_login(rt, at, got.get("expires_in"), got.get("answer_key"), got.get("grant_id"), computer=True)
        rt = at = None
        write_private(EMAIL_LOGIN_FILE, json.dumps(dict({"at": int(time.time())}, **(
            {"email": {"salt": email["salt"], "h": email["h"]}} if isinstance(email, dict)
            and isinstance(email.get("salt"), str) and isinstance(email.get("h"), str) else {}))))
        _change_signin(SIGNIN_DEVICE, "email sign-in")
        return True
    return False


LOGIN_SYNC_FAILED_LINE = "Not done: datastash could not be reached. Type **dds sync** again in a minute."
