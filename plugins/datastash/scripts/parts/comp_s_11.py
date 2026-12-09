def bare_code_of(text, sid):
    """XLI-530 item 3: the person's whole prompt is just 6 digits while a code request is open on this computer, within 10
    minutes after the plugin asked this session for it (review ruling 2): that code, else None. dds sync CODE works at
    any time."""
    m = BARE_CODE_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 80 else None
    return m.group(1) if m and signin_asked(sid) and _open_code_req(sid) is not None else None


def _email_digest(email, salt):
    return hashlib.sha256(f"datastash-login-email-v1:{salt}:{email.strip().lower()}".encode()).hexdigest()


def _login_email_matches(email):
    """XLI-530 item 1: True when this computer's login signed in with this email, False when with another one, None when
    not known (a login from before 1.0.94, or a fleet key). Only a salted digest is kept on this computer, never the email."""
    rec = read_json(EMAIL_LOGIN_FILE, {})
    e = rec.get("email") if isinstance(rec, dict) else None
    if not (isinstance(e, dict) and isinstance(e.get("salt"), str) and isinstance(e.get("h"), str)):
        return None
    return hmac.compare_digest(_email_digest(email, e["salt"]), e["h"])
