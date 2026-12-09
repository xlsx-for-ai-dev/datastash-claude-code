def _set_aside(path):
    """Move a file to the off folder (never deleted)."""
    try:
        os.makedirs(OFF, mode=0o700, exist_ok=True)
        os.replace(path, os.path.join(OFF, f"{os.path.basename(path)}.{time.strftime('%Y%m%d-%H%M%S')}"))
    except OSError:
        pass


INTERACTIVE_HOSTS = ("cli", "claude-desktop", "claude-vscode")  # CLAUDE_CODE_ENTRYPOINT of sessions a person sits at


def interactive_run():
    for f in (sys.stdin, sys.stdout):
        try:
            if f is not None and f.isatty():
                return True
        except (ValueError, OSError):
            pass
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT") in INTERACTIVE_HOSTS


def _open_browser(url):
    """Open url in the person's own browser (a graphical one only: never a terminal browser), and only for a person
    at a terminal or an interactive Claude Code session: never in a non-interactive run (`claude -p`, SDK, CI), even
    with a display set (EPM INFO). True when started."""
    if not interactive_run():
        return False
    if sys.platform == "darwin":
        cmd = ["open", url]
    elif sys.platform.startswith("win"):
        cmd = ["cmd", "/c", "start", "", url]
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        cmd = ["xdg-open", url]
    else:
        return False
    if shutil.which(cmd[0]) is None:
        return False
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False
