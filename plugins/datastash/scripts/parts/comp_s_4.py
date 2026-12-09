def _spawn_starter():
    """The hooks' start runs in its own detached process, so a hook that ends on its time limit never strands a code
    datastash already issued: the starter saves it, and this or the next hook shows it (EPM L2)."""
    try:
        subprocess.Popen([sys.executable, os.path.realpath(__file__), "login", "--start"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def device_sign_in(hook=False, timeout=30):
    """This computer's device sign-in: (info, why) as _start_code. A typed datastash login starts in this process; the
    hooks hand the start to a detached starter and wait at most timeout seconds for the code it saves."""
    if not hook:
        return _start_code(False, timeout)
    cur = _pending_code()
    if cur:
        _ensure_poller()
        return dict(cur, new=False, opened=False), None
    if _start_blocked(True):
        return None, "paused"
    if not _spawn_starter():
        return None, "could not start the background helper that starts the login"
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(0.1)
        cur = _pending_code()
        if cur:
            return dict(cur, new=True), None
        if _start_blocked(True):
            return None, "datastash did not start the login"
    return None, "no answer in time (the code, if datastash sends one, is shown at the next session start)"


def person_sign_in_text(info, legacy=False):
    """The line the person sees (Claude Code shows a hook's systemMessage to the person, not to the AI's task)."""
    mins = max(1, int((info["until"] - time.time() + 59) // 60))
    tail = f"The code works for {mins} more minute{'s' if mins != 1 else ''}."
    if info.get("opened"):
        tail = "A datastash page opened in your browser. " + tail
    if legacy:
        return (f"datastash has a new sign-in for this computer. Open {info['url']} and type the code "
                f"{info['user_code']}. Your current connector sign-in keeps working in the meantime.\n{tail}")
    # XLI-375 plan item 1: one line. The browser's datastash session (or one Google sign-in) carries the rest.
    return (f"To add this computer to your datastash, open {info['url']} and type the code {info['user_code']}"
            f" (it works for {mins} more minute{'s' if mins != 1 else ''}"
            + ("; the page is open in your browser" if info.get("opened") else "") + ").")
