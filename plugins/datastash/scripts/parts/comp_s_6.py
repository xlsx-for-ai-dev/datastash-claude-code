def _device_name():
    """The name the approval page shows for this computer: its host name, or DATASTASH_DEVICE_NAME when set (a label
    only; the end-to-end proof names its throwaway computer with it)."""
    env = re.sub(r"[^A-Za-z0-9._ -]", "", os.environ.get("DATASTASH_DEVICE_NAME", ""))[:60].strip()
    if env:
        return env
    try:
        return socket.gethostname()[:60] or "computer"
    except OSError:
        return "computer"


def _device_os():
    if sys.platform == "darwin":
        v = platform.mac_ver()[0]
        return f"macOS {v}".strip()
    if sys.platform.startswith("linux"):
        return "Linux"
    if sys.platform.startswith("win"):
        return "Windows"
    return platform.system() or "unknown"


LOGIN_POLL_MAX = 30 * 60  # the longest code life datastash gives (the poll waits until the code ends)


def cmd_login(args):
    """Start this computer's datastash login: print the code, open the approval page, and leave a background helper to
    finish it. AI-facing lines. --check: signed in yes / waiting / no. --poll: the background helper itself."""
    if args == ["--check"]:
        if signed_in():
            print("signed in: yes (this computer is signed in to datastash)")
            print(f"if the datastash connector's tools are not in this session: {NO_MCP_AI}")
        elif _pending_live():
            print("signed in: waiting (the person has not approved the code yet)")
        else:
            print("signed in: no (run datastash login)")
        return 0
    if args == ["--start"]:  # the hooks' detached starter (see _spawn_starter); prints nothing
        try:
            _start_code(hook=True, timeout=20)
        except Exception:
            pass
        return 0
    if args == ["--poll"]:
        return _login_poll()
    if args:
        die("usage: datastash login  |  datastash login --check")
    info, why = device_sign_in(hook=False)
    if info is None:
        die(f"datastash did not start the login ({why}); try again in a few minutes")
    code, url = info["user_code"], info["url"]
    mins = max(1, int((info["until"] - time.time() + 59) // 60))
    print(f"code: {code}" + ("" if info["new"] else " (the code already shown to the person; no new sign-in started)"))
    print(f"page: {url}" + (" (opened in the person's browser)" if info["opened"] else " (the person opens it, on any device)"))
    where = "A datastash page opened in your browser. Type" if info["opened"] else f"Open {url} and type"
    print(f'tell the person, in plain words: "{where} the code {code} there." The code works for '
          f'{mins} more minute{"s" if mins != 1 else ""}. When the person says it is done, run datastash login --check.')
    return 0


class _login_lock:
    """login.lock, held (blocking, up to 30 s) while a new login is saved; without file locks it just saves."""

    def __enter__(self):
        self.fd = None
        if fcntl is None:
            return self
        try:
            self.fd = os.open(LOGIN_LOCK_FILE, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError:
            return self
        end = time.time() + 30
        while time.time() < end:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                time.sleep(0.1)
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(self.fd)
        return False
