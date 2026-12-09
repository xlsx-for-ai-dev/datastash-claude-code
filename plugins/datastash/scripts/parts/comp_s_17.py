def signed_out_self_line(inp):
    """The session start's one line on a signed-out computer, once per session."""
    got = signed_out_self()
    if got is None:
        return None
    sid = _sid(inp)
    if sid is not None:
        mark = os.path.join(STATE, f"signed-out-said-{sid}")
        if os.path.exists(mark):
            return None
        ensure_dirs()
        write_private(mark, json.dumps({"at": int(time.time())}))
    return SIGNED_OUT_SELF_LINE.format(why=got[0], day=got[1])


# --- XLI-441 (1.0.40 review LOW #2): systemd-creds worked when the login was saved encrypted, and does not any more (the
# tool removed, DATASTASH_NO_CREDS=1 set later, or the user's credential key lost). The file is still there, so the
# login looks present, but no token comes back: say plainly, once per session, that one typed sign-in fixes it.
CREDS_LOCKED_LINE = ("This computer's datastash sign-in is saved encrypted, and systemd-creds can't open it here any more. "
                     "Type **dds sync you@email.com** once to sign this computer in again.")
