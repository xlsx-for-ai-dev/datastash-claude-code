def _cc_project_folder(cwd):
    """The folder name Claude Code gives a working folder under <CLAUDE_DIR>/projects: every character that is not a
    letter or digit becomes "-" (a name over 200 characters is cut there and gets a "-<hash>" tail). None for no cwd."""
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return None
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _new_folder_ok(folder, cwd):
    """A folder Claude Code never ran in has no projects/<folder> yet when the first prompt's hooks run (Claude Code
    makes it with the transcript, after them). Accept that missing folder only when it is the one Claude Code names for
    this session's own working folder, so the path can point nowhere else once it appears."""
    want = _cc_project_folder(cwd)
    if want is None or not re.fullmatch(r"[A-Za-z0-9-]{1,255}", folder or ""):
        return False
    return folder == want or (len(want) > 200 and folder.startswith(want[:200] + "-"))


def _transcript_ok(path, sid, must_exist=True, cwd=None):
    """True when path is this session's own Claude Code transcript: <CLAUDE_DIR>/projects/<folder>/<session id>.jsonl, a
    regular file of this user (not a link). must_exist=False (the prompt hook, before Claude Code writes the file): a
    missing file is accepted when its folder is there, or (a folder's first session, XLI-390) when the folder is missing
    too but is the one Claude Code names for cwd. Every later read checks the real file again (must_exist=True)."""
    if not isinstance(path, str) or not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return False
    root = os.path.realpath(os.path.join(CLAUDE_DIR, "projects"))
    rp = os.path.realpath(path)
    if not rp.startswith(root + os.sep) or os.path.basename(rp) != sid + ".jsonl" or os.path.dirname(os.path.dirname(rp)) != root:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        if must_exist:
            return False
        folder = os.path.dirname(rp)
        if os.path.isdir(folder):
            return True  # a new session's transcript comes after the hook
        # a folder's first session: nothing there yet (not even a link) and it is this session's own folder name
        # (Claude Code's own projects folder may be new too: there, or not there at all, never a dangling link)
        return (not os.path.lexists(folder) and (os.path.isdir(root) or not os.path.lexists(root))
                and _new_folder_ok(os.path.basename(folder), cwd))
    return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()


def _typed_text(v):
    """The text of a transcript entry the person typed (a user entry with only text, not a tool result, not a meta or
    side-chain entry), else None."""
    if v.get("type") != "user" or v.get("isMeta") or v.get("isSidechain") or v.get("isCompactSummary"):
        return None
    msg = v.get("message") if isinstance(v.get("message"), dict) else {}
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list) and c and all(isinstance(x, dict) and x.get("type") == "text" and isinstance(x.get("text"), str) for x in c):
        return "".join(x["text"] for x in c)
    return None


# XLI-420: the Claude desktop app's Code tab runs Claude Code as a host (entrypoint "claude-desktop", stream-json in), so
# a line the person types there is written with promptSource "sdk"; the host stamps the keyboard line origin.kind
# "human" (Claude Code's own contract: a host wrapping keyboard input must stamp {kind:'human'}; an absent origin fails
# closed), and Claude Code then writes turnOrigin "human". A plain `claude -p` or SDK run has no origin at all.
DESKTOP_HOSTS = ("claude-desktop",)


# Review 1 HIGH: the entrypoint and the stamp are both set by whoever starts Claude Code
# (`CLAUDE_CODE_ENTRYPOINT=claude-desktop claude -p --input-format stream-json` with origin human writes the same entry),
# so the transcript never proves the desktop app. The desktop shape counts only when the real process table also shows
# it (desktop_host_proven, read in the hook itself): this session's Claude Code was not started with -p/--print, no
# Claude Code (or node) runs above it, and the processes right above it are the desktop app's own (DESKTOP_APP_CHAIN).
# Anything that can't be read refuses.
CC_PROC_NAMES = ("claude", "claude.exe", "node", "node.exe", "bun", "bun.exe")  # Claude Code itself (exact names)
HEADLESS_FLAGS = ("-p", "--print")
# (process name, app bundle or "") of the desktop app's processes right above its Claude Code, nearest first, taken from
# a capture of the real app (`datastash doctor`, "process chain" line). Empty until that capture: nothing matches, so
# the desktop shape is refused everywhere (the 1.0.25 behaviour).
DESKTOP_APP_CHAIN = ()
FLAG_RE = r"-{1,2}[A-Za-z][A-Za-z0-9\-]{0,40}"


def _headless(flags):
    """XLI-432: started headless when any option is a single-dash short-flag group holding p (-p, -dp, -pd, -xp) or
    any --print... form (the 1.0.28 review: `claude -dp` runs in print mode)."""
    return any(f.startswith("--print") or (f.startswith("-") and not f.startswith("--") and "p" in f[1:])
               for f in flags)


def _proc_row(pid):
    """(parent pid, executable path, argv) of a process from the real process table (/proc, else ps), or None."""
    row = _proc_row_full(pid)
    return row[:3] if row else None


def _proc_row_full(pid):
    """_proc_row plus whether argv holds each argument whole (False: ps's joined args line, split on spaces, so it is
    good for option names and host checks only, never for the start-argument exact match)."""
    if os.path.isdir("/proc/self"):
        try:
            with open(f"/proc/{pid}/stat") as f:
                st = f.read()
            ppid = int(st[st.rindex(")") + 2:].split()[1])
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [x.decode("utf-8", "replace") for x in f.read().split(b"\0") if x]
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
                exe = exe[:-len(" (deleted)")] if exe.endswith(" (deleted)") else exe  # a binary updated since
            except OSError:
                exe = argv[0] if argv else ""
            return ppid, exe, argv, True
        except (OSError, ValueError, IndexError):
            return None
    try:
        a = subprocess.run(["ps", "-ww", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=3).stdout.strip()
        ppid, _, comm = a.partition(" ")
        if not comm.strip():
            return None
        if sys.platform == "darwin":
            # XLI-489 review L1: the kernel's own argument list (KERN_PROCARGS2), each argument whole. The kernel gives
            # it only for this user's own processes (review cycle 2 H1: the root-owned /usr/bin/login under Terminal,
            # iTerm2 or sshd is unread), so for any other process ps's args line is the fallback (ps is setuid root),
            # marked split: used for option names and host checks only, never for the start-argument match. One
            # unread process never makes the whole chain unread.
            argv = _darwin_argv(int(pid))
            if argv is not None:
                return int(ppid), comm.strip(), argv, True
        b = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=3).stdout.strip()
        if not b:
            return None  # neither the kernel nor ps read its arguments: unread (fail safe)
        return int(ppid), comm.strip(), b.split(), False
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _parse_procargs2(raw):
    """macOS KERN_PROCARGS2's buffer as the argument list, each argument whole, or None: argc (a C int), the exec
    path, NUL padding, then argc NUL-ended arguments (the environment follows; never read)."""
    try:
        if not isinstance(raw, (bytes, bytearray)) or len(raw) < 5:
            return None
        argc = int.from_bytes(raw[:4], sys.byteorder, signed=True)
        if not 0 < argc <= 65536:
            return None
        end = raw.index(b"\0", 4)  # the end of the exec path
        k = end
        while k < len(raw) and raw[k] == 0:
            k += 1
        out = []
        while len(out) < argc:
            nul = raw.index(b"\0", k)  # an argument cut short by the buffer: unread
            out.append(bytes(raw[k:nul]).decode("utf-8", "replace"))
            k = nul + 1
        return out
    except (ValueError, IndexError, TypeError):
        return None


def _darwin_argv(pid):
    """macOS: a process's arguments, each whole, from sysctl KERN_PROCARGS2 (the call ps itself makes), or None."""
    try:
        import ctypes
        libc = _cdll(_libc_name())
        size = ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
        argmax = ctypes.c_int(0)
        mib = (ctypes.c_int * 2)(1, 8)  # CTL_KERN, KERN_ARGMAX
        if libc.sysctl(mib, 2, ctypes.byref(argmax), ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
            return None
        if not 0 < argmax.value <= (1 << 24):
            return None
        buf = ctypes.create_string_buffer(argmax.value)
        size = ctypes.c_size_t(argmax.value)
        mib = (ctypes.c_int * 3)(1, 49, int(pid))  # CTL_KERN, KERN_PROCARGS2, pid
        if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
            return None
        return _parse_procargs2(buf.raw[:min(size.value, argmax.value)])
    except Exception:  # noqa: BLE001
        return None


def process_chain():
    """Every process above this one, nearest first, as {"name", "bundle", "flags"}: the executable's file name, the
    app bundle it sits in ("Claude.app", or ""), and only the option names it was started with (no values, no paths).
    None when any step can't be read (fail closed)."""
    chain, pid = [], os.getppid()
    for _ in range(40):
        if pid <= 1:
            return chain
        row = _proc_row(pid)
        if row is None:
            return None
        ppid, exe, argv = row
        parts = (exe or "").replace("\\", "/").split("/")
        bundle = next((x for x in reversed(parts[:-1]) if x.endswith(".app")), "")
        flags = []
        for x in argv[1:]:
            f = x.split("=", 1)[0]
            if re.fullmatch(FLAG_RE, f) and f not in flags:
                flags.append(f)
        # XLI-432 (1.0.37 review MEDIUM-A): headless is read over every option; only the doctor's list is capped.
        # XLI-489: the pid (the person gate reads that process's start env and arguments), the stream-json options
        # read over every option, a Claude Code run as a script, and the person host this executable really is.
        script = parts[-1] in ("node", "node.exe", "bun", "bun.exe") and any(
            "claude-code" in a.replace("\\", "/") or a.replace("\\", "/").endswith("/claude") for a in argv[1:3])
        chain.append({"name": parts[-1][:60], "bundle": bundle[:60], "flags": flags[:16], "headless": _headless(flags),
                      "pid": pid, "stream": any(f in STREAM_FLAGS for f in flags), "cc_script": script,
                      "host": _host_tag(pid, exe)})
        if ppid == pid:
            return None
        pid = ppid
    return None


def desktop_host_proven(chain=None):
    """XLI-420: True only when the process table shows this hook under the desktop app's own Claude Code: the nearest
    Claude Code above it was not started headless (-p/--print), the processes right above that one are
    DESKTOP_APP_CHAIN, and no Claude Code (or node) runs anywhere above it. Anything unread or unknown: False."""
    try:
        chain = process_chain() if chain is None else chain
        if not chain or not DESKTOP_APP_CHAIN:
            return False
        i = next((n for n, c in enumerate(chain) if c["name"] in CC_PROC_NAMES), None)
        if i is None or chain[i].get("headless") or _headless(chain[i]["flags"]):
            return False
        above = chain[i + 1:]
        if [(c["name"], c["bundle"]) for c in above[:len(DESKTOP_APP_CHAIN)]] != [tuple(x) for x in DESKTOP_APP_CHAIN]:
            return False
        return not any(c["name"] in CC_PROC_NAMES for c in above)
    except Exception:  # noqa: BLE001
        return False


def _is_cc(c):
    """A Claude Code process: its exact executable names, or a native install's version-named binary (claude/versions)."""
    return c["name"] in CC_PROC_NAMES or bool(re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,6}", c["name"]))


def terminal_host_proven(chain=None):
    """XLI-430: True only when the process table shows this hook under a Claude Code the person runs in a terminal: the
    nearest Claude Code above it was not started headless (-p/--print) and no other Claude Code runs above it (one
    started by a tool call of another session). Read in the prompt hook itself. Anything unread or unknown: False."""
    try:
        chain = process_chain() if chain is None else chain
        if not chain:
            return False
        i = next((n for n, c in enumerate(chain) if _is_cc(c)), None)
        if i is None or chain[i].get("headless") or _headless(chain[i]["flags"]):
            return False
        return not any(_is_cc(c) for c in chain[i + 1:])
    except Exception:  # noqa: BLE001
        return False


# --- XLI-489: the person gate. A person-only step (a setting on or off, install, uninstall, sign-in, sync, main, the
# CLI's off NAME / time-per-card off / logout typed in Claude Code, ...) is handed to the typed checker only when the
# prompt hook's own process table shows a prompt the person typed in their own session. Refused, read in the hook:
#   headless  the Claude Code above the hook was started -p / --print (any short-flag group holding p);
#   sdk       an SDK entrypoint (sdk-cli, sdk-ts, sdk-py, ...), in the hook's env or that Claude Code's start env, or a
#             stream-json run (--input-format, --output-format, --sdk-url) with no proven person host above it;
#   nested    another Claude Code runs above that one;
#   started   (Linux) that Claude Code's start env holds CLAUDECODE=1: it was started from a Claude Code tool call (an
#             agent's tmux, a terminal an agent opened);
#   unproven  the entrypoint names a person host (claude-desktop, claude-vscode) that the process table does not show:
#             the env var alone never counts (review H1: `CLAUDE_CODE_ENTRYPOINT=claude-vscode claude` in a tmux);
#   argv      the prompt is, word for word, one whole argument that Claude Code was started with (its first prompt).
# A refusal blocks the prompt with one fixed Not done line: no model turn, nothing saved, started or sent. The gate only
# refuses; what proves the person typed it is still the transcript checker (a piped or echoed hook input has no typed
# entry, so nothing changes). Nothing read (no process table, no Claude Code seen) and no host claimed: the checker
# decides, as before.
STREAM_FLAGS = ("--input-format", "--output-format", "--sdk-url")
PERSON_HOST_ENTRYPOINTS = {"claude-desktop": "desktop", "claude-vscode": "vscode"}
# A person host is the real app's own executable, read from the kernel (never from a name or the env): on macOS the
# outermost app bundle of the process's real path, installed in /Applications or ~/Applications; on Linux VS Code's
# `code`, a root-owned executable in root-owned folders (an agent can't plant one there).
# The desktop app's Code tab (the owner's Mac, captured 11-30, ~/x/ops/desktop-process-chain-20261130.md): launchd >
# /Applications/Claude.app/Contents/MacOS/Claude > its Contents/Helpers/disclaimer (--pgroup -- <claude> <flags>) > the
# app's own Claude Code in Application Support, run stream-json in and out; no shell in between. Exactly that counts.
DESKTOP_CC_RE = re.compile(r"/Library/Application Support/Claude/claude-code/\d{1,4}\.\d{1,4}\.\d{1,6}/[0-9a-f]{6,64}"
                           r"/claude\.app/Contents/MacOS/claude")
DESKTOP_CHAIN_SHAPE = ("desktop:disclaimer", "desktop:main")  # right above that Claude Code, nearest first, then launchd
MAC_HOST_BUNDLES = {"Claude.app": "desktop", "Visual Studio Code.app": "vscode", "Code.app": "vscode"}
LINUX_HOST_NAMES = {"code": "vscode"}
STRICT_CC_NAMES = ("claude", "claude.exe")
# The two privacy and consent opt-outs a proven person host may give from its own prompt line (PM ruling, review H2):
# they only narrow what agents may do. Every other step there waits for XLI-420.
HOST_NARROW_KINDS = ("chats_off", "standing_off")
PERSON_ONLY_LINE = "Not done: this changes only when you type it yourself in your own Claude Code session. Nothing changed."
STARTED_LINE = ("Not done: this Claude Code was started from another Claude Code's tool call (an agent's tmux or "
                "terminal), so datastash can't tell that you typed it. Open your own terminal app, start claude there, "
                "and type it again. Nothing changed.")
UNPROVEN_HOST_LINE = ("Not done: datastash couldn't confirm this is the Claude desktop app or VS Code, so it can't tell "
                      "that you typed it. Type it in Claude Code in your own terminal. Nothing changed.")
HOST_LATER_LINE = ("Not done: in the desktop app's Code tab, datastash can check only **do not save my sessions** and "
                   "**standing yes off** so far. Type this one in Claude Code in your terminal. Nothing changed.")
# XLI-489 review M1 + M3 (PM ruling, cycle 2): VS Code is not a proven person host on macOS or Linux until a real capture
# of the VS Code panel's process chain exists (XLI-420). Off: every person step typed in the panel, the two opt-outs
# included, gets VSCODE_LINE. The code path below stays for that capture; turn this on only with it.
VSCODE_HOST_PROVEN = False
VSCODE_LINE = ("Not done: datastash can't yet confirm a line typed in the VS Code panel. Type this in your own terminal: "
               "start claude there and type it again (VS Code's built-in terminal works too). Nothing changed.")


def _cdll(name):
    import ctypes
    return ctypes.CDLL(name)


def _libc_name():
    import ctypes.util
    return ctypes.util.find_library("c") or "/usr/lib/libSystem.B.dylib"


def _pidpath_libs():
    """Where proc_pidpath is looked up, in order: libproc, then the system C library (libSystem exports it too)."""
    import ctypes.util
    return [("libproc", ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"), ("libc", _libc_name())]


def _darwin_exe_via(pid):
    """(real executable path, "libproc" or "libc") from the kernel's proc_pidpath, or (None, None) when both fail."""
    for which, name in _pidpath_libs():
        try:
            import ctypes
            lib = _cdll(name)
            buf = ctypes.create_string_buffer(4096)
            n = lib.proc_pidpath(int(pid), buf, ctypes.c_uint32(4096))
            if n > 0 and buf.value:
                return buf.value.decode("utf-8", "replace"), which
        except Exception:  # noqa: BLE001
            continue
    return None, None


def _darwin_exe(pid):
    """macOS: the real executable path of a process, from the kernel (proc_pidpath: libproc, else the system C
    library), or None when both fail (fail safe: no host tag, so no host is proven)."""
    return _darwin_exe_via(pid)[0]


def _root_owned(path):
    """True when the file and every folder above it are root's and writable by no one else (Linux)."""
    try:
        p = os.path.realpath(path)
        while True:
            st = os.stat(p)
            if st.st_uid != 0 or st.st_mode & 0o022:
                return False
            if p == "/":
                return True
            p = os.path.dirname(p)
    except (OSError, ValueError, TypeError):
        return False


def _host_tag(pid, exe):
    """The person-host part this process really is, from its real executable path, else "":
    "desktop:main" (/Applications/Claude.app/Contents/MacOS/Claude), "desktop:disclaimer" (the app's own
    Contents/Helpers/disclaimer, which starts its Claude Code), "desktop:cc" (the app's own Claude Code under
    ~/Library/Application Support/Claude/claude-code/<version>/<hash>/claude.app/Contents/MacOS/claude), "desktop" (any
    other process of Claude.app), or "vscode" (VS Code's own executable). Never raises."""
    try:
        if sys.platform == "darwin":
            path = _darwin_exe(pid) or ""
            home = os.path.realpath(HOME)
            if path.startswith(home + "/") and DESKTOP_CC_RE.fullmatch(path[len(home):]):
                return "desktop:cc"  # the app's own Claude Code, in this login's own Application Support
            parts = path.split("/")
            k = next((n for n, x in enumerate(parts) if x.endswith(".app")), None)  # the outermost bundle
            if k is None or "/".join(parts[:k]) not in ("/Applications", os.path.join(os.path.realpath(HOME), "Applications")):
                return ""
            tag = MAC_HOST_BUNDLES.get(parts[k], "")
            if tag == "desktop":
                inner = "/".join(parts[k + 1:])
                return {"Contents/MacOS/Claude": "desktop:main", "Contents/Helpers/disclaimer": "desktop:disclaimer"}.get(
                    inner, "desktop") if "/".join(parts[:k]) == "/Applications" else "desktop"
            return tag
        if sys.platform.startswith("linux"):
            tag = LINUX_HOST_NAMES.get(os.path.basename(exe or ""), "")
            return tag if tag and _root_owned(exe) else ""
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _start_env(pid):
    """Linux: the environment a process was started with ({name: value}), or None when it can't be read."""
    try:
        with open(f"/proc/{int(pid)}/environ", "rb") as f:
            raw = f.read()
    except (OSError, ValueError, TypeError):
        return None
    out = {}
    for x in raw.split(b"\0"):
        k, eq, v = x.partition(b"=")
        if eq:
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return out


def _strict_cc(c):
    """Surely a Claude Code (the nested check): its own binary names, a native install's version-named binary, or node
    or bun running Claude Code's own script. A plain node (an editor's extension host, a dev server) is not counted."""
    name = c.get("name") or ""
    return name in STRICT_CC_NAMES or bool(re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,6}", name)) or c.get("cc_script") is True


def _words(s):
    return " ".join(str(s).split()).casefold()


def _is_start_arg(pid, prompt):
    """True when the prompt equals, word for word, one WHOLE argument that Claude Code was started with (trimmed and
    compared exactly; never a part of one: a first prompt "Finish setup: type dds sync" never refuses a typed
    "datastash sync")."""
    want = _words(prompt)
    row = _proc_row_full(int(pid)) if want and isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 else None
    # (an argument list split from ps's line is never compared: its words are not the start arguments; skipped)
    return bool(row) and row[3] is True and any(_words(a) == want for a in (row[2] or [])[1:])


def person_host(chain=None, env=None):
    """"desktop" or "vscode" only when the process table proves that host: the entrypoint names it, the nearest Claude
    Code above the hook was not started -p, the processes right above it are that host's own executable (one or more,
    _host_tag), no Claude Code runs anywhere above it, and on macOS the host's top process is the app itself (its parent
    is launchd); on Linux neither that Claude Code nor the host was started from a Claude Code tool call, and Claude
    Code's own start env names the same entrypoint. Anything unread or unknown: None."""
    try:
        env = os.environ if env is None else env
        want = PERSON_HOST_ENTRYPOINTS.get(str(env.get("CLAUDE_CODE_ENTRYPOINT") or "").strip())
        chain = process_chain() if chain is None and want else chain
        if want is None or not chain:
            return None
        i = next((n for n, c in enumerate(chain) if _is_cc(c)), None)
        if i is None or chain[i].get("headless") or _headless(chain[i].get("flags") or []):
            return None
        above = chain[i + 1:]
        if any(_is_cc(c) or _strict_cc(c) for c in above):
            return None
        if want == "desktop":
            # exactly the captured shape: the app's own Claude Code, the disclaimer helper, the app, then launchd
            if (sys.platform != "darwin" or chain[i].get("host") != "desktop:cc"
                    or tuple(c.get("host") for c in above) != DESKTOP_CHAIN_SHAPE):
                return None
            return want
        if not VSCODE_HOST_PROVEN:
            return None  # XLI-489 M1 + M3: VS Code is not a proven host until a real capture exists (XLI-420)
        run = 0  # VS Code (no capture of a real one yet): one or more of its own processes right above, nothing else
        while run < len(above) and above[run].get("host") == want:
            run += 1
        if run == 0 or (sys.platform == "darwin" and run != len(above)):
            return None
        if sys.platform.startswith("linux"):
            for n, c in enumerate([chain[i]] + above[:run]):
                se = _start_env(c.get("pid"))
                if se is None or se.get("CLAUDECODE") == "1" or se.get("ELECTRON_RUN_AS_NODE"):
                    return None  # (review M1: VS Code's Electron run as a plain node is not the editor)
                if n == 0 and PERSON_HOST_ENTRYPOINTS.get(se.get("CLAUDE_CODE_ENTRYPOINT", "").strip()) != want:
                    return None
        return want
    except Exception:  # noqa: BLE001
        return None


def _unproven_route(ep):
    """The refusal of a claimed person host the process table does not prove: "vscode" while VS Code is not a proven
    host (its own line: type it in your own terminal), else "unproven"."""
    return "vscode" if ep == "claude-vscode" and not VSCODE_HOST_PROVEN else "unproven"


def person_gate(prompt=None, chain=None, env=None):
    """XLI-489: None when this prompt hook may hand a person-only step to the checker, else the route it came by
    ("headless", "sdk", "nested", "started", "unproven", "vscode" or "argv"). Read in the prompt hook itself."""
    try:
        env = os.environ if env is None else env
        ep = str(env.get("CLAUDE_CODE_ENTRYPOINT") or "").strip()
        claimed = ep in PERSON_HOST_ENTRYPOINTS
        if ep.lower().startswith("sdk"):
            return "sdk"
        chain = process_chain() if chain is None else chain
        i = next((n for n, c in enumerate(chain) if _is_cc(c)), None) if chain else None
        if i is None:
            return _unproven_route(ep) if claimed else None
        c, flags = chain[i], chain[i].get("flags") or []
        if c.get("headless") or _headless(flags):
            return "headless"
        if any(_strict_cc(x) for x in chain[i + 1:]):
            return "nested"
        if sys.platform.startswith("linux") and i > 0:
            return "toolcall"  # XLI-1269: a real hook's own parent is Claude Code; a shell between is a tool call (Linux only)
        se = _start_env(c.get("pid")) if sys.platform.startswith("linux") else None
        if se is not None and se.get("CLAUDECODE") == "1":
            return "started"
        if se is not None and se.get("CLAUDE_CODE_ENTRYPOINT", "").strip().lower().startswith("sdk"):
            return "sdk"
        host = person_host(chain, env) if claimed else None
        if claimed and host is None:
            return _unproven_route(ep)
        if (c.get("stream") or any(f in STREAM_FLAGS for f in flags)) and host is None and not desktop_host_proven(chain):
            return "sdk"  # (XLI-420's own desktop proof still counts once its app chain is filled in)
        if isinstance(prompt, str) and _is_start_arg(c.get("pid"), prompt):
            return "argv"
        return None
    except Exception:  # noqa: BLE001
        return None


_GATE = {}  # this hook process's gate answers, by prompt, and the route of a refusal ("route")


def gate_refused(prompt):
    """The person gate for this prompt, read once per hook process; a refusal is kept for the prompt hook's answer."""
    key = prompt if isinstance(prompt, str) else ""
    if key not in _GATE:
        _GATE[key] = person_gate(prompt)
        if _GATE[key]:
            log("status", f"person gate: refused ({_GATE[key]})")
    if _GATE[key]:
        _GATE["route"] = _GATE[key]
    return _GATE[key]


def gate_line(prompt, route=None):
    """The fixed Not done line for a refused step (DDS implementation keeps its own, XLI-503)."""
    try:
        if onboard_phrase(prompt) == IMPLEMENT_KIND:
            return _plain_typed(IMPLEMENT_NOT_TYPED_LINE)
    except Exception:  # noqa: BLE001
        pass
    return _plain_typed({"started": STARTED_LINE, "unproven": UNPROVEN_HOST_LINE, "vscode": VSCODE_LINE}.get(route,
                                                                                                    PERSON_ONLY_LINE))


def gate_block(inp):
    """The prompt hook's answer to a refused step: a blocked prompt, so Claude Code shows the fixed line word for word,
    no model turn runs, and nothing is saved, started or sent."""
    p = inp.get("prompt") if isinstance(inp, dict) else None
    print(json.dumps({"decision": "block", "reason": gate_line(p, _GATE.get("route")),
                      "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}))
    return 0


def chain_line():
    """The doctor's "process chain" line: process names, app bundles and option names only."""
    chain = process_chain()
    if chain is None:
        return "process chain: can't be read here"
    show = [_clean(c["name"], 60) + (f" ({_clean(c['bundle'], 60)})" if c["bundle"] else "")
            + (f" [{' '.join(c['flags'])}]" if c["flags"] else "") for c in chain]
    return ("process chain (nearest first): " + " > ".join(show)
            + ("; desktop app: yes" if desktop_host_proven(chain) else "; desktop app: not proven"))


def _path_pattern(path):
    """A path reduced to its pattern for the host proof: the home folder as ~, any other user's folder as <user>, a
    version as <version>, a hash folder as <hash>; nothing else of the person's."""
    p = str(path or "").replace("\\", "/")
    home = os.path.realpath(HOME)
    if home not in ("", "/") and (p == home or p.startswith(home + "/")):
        p = "~" + p[len(home):]
    p = re.sub(r"^/(Users|home)/[^/]+", r"/\1/<user>", p)
    p = re.sub(r"(?<=/)\d{1,4}\.\d{1,4}\.\d{1,6}(?=/|$)", "<version>", p)
    p = re.sub(r"(?<=/)[0-9a-f]{6,64}(?=/|$)", "<hash>", p)
    return _clean(p, 200)


def _real_exe(pid):
    """A process's real executable path from the kernel (macOS proc_pidpath, Linux /proc/PID/exe), or ""."""
    if sys.platform == "darwin":
        return _darwin_exe(pid) or ""
    try:
        return os.readlink(f"/proc/{int(pid)}/exe")
    except (OSError, ValueError, TypeError):
        return ""


def host_proof_lines(chain=None, env=None):
    """`datastash doctor --host-proof`: what the process table proves for this session: the host claimed, proven yes
    or no, the gate's answer, the macOS path lookup, and the chain's shape (paths as patterns, no user names)."""
    env = os.environ if env is None else env
    chain = process_chain() if chain is None else chain
    ep = str(env.get("CLAUDE_CODE_ENTRYPOINT") or "").strip()
    claimed = PERSON_HOST_ENTRYPOINTS.get(ep) or "none (a terminal or other)"
    shown_ep = ep if ep in PERSON_HOST_ENTRYPOINTS or ep in ("cli", "") or ep.startswith("sdk") else "other"
    host = person_host(chain, env) if ep in PERSON_HOST_ENTRYPOINTS else None
    route = person_gate(None, chain=chain, env=env)
    lines = ["datastash doctor --host-proof (this session's process chain; information only)",
             f"host claimed: {claimed} (entrypoint {shown_ep or 'unset'})",
             f"host proven: {'yes (' + host + ')' if host else 'no'}",
             f"person gate: {'passes' if route is None else 'refused (' + route + ')'}"]
    if ep == "claude-vscode" and not VSCODE_HOST_PROVEN:
        lines.append("note: VS Code is not a proven host yet (XLI-420): its steps are typed in a terminal")
    if sys.platform == "darwin":
        _p, which = _darwin_exe_via(os.getpid())
        lines.append(f"macOS real-path lookup: {'works (' + which + ')' if which else 'failed (no host can be proven)'}")
    if chain is None:
        lines.append("chain: can't be read here")
        return lines
    lines.append(f"chain (nearest first, {len(chain)} processes, then launchd or init):")
    for n, c in enumerate(chain):
        bits = [_path_pattern(c.get("name"))]
        if c.get("host"):
            bits.append(f"host={c['host']}")
        if c.get("flags"):
            bits.append("[" + " ".join(c["flags"]) + "]")
        if c.get("headless"):
            bits.append("headless")
        bits.append(_path_pattern(_real_exe(c.get("pid"))) or "(path unread)")
        if sys.platform == "darwin" and isinstance(c.get("pid"), int):
            row = _proc_row_full(c["pid"])  # review cycle 2 H1: another user's process (login, sshd) reads via ps
            bits.append("args: " + ("kernel" if row and row[3] else "ps (options only)" if row else "unread"))
        lines.append(f"  {n + 1}. " + " ".join(bits))
    return lines


def cmd_host_proof():
    for line in host_proof_lines():
        print(line)
    return 0


def _desktop_typed(v, desktop=False):
    """The desktop Code tab's typed line: entrypoint "claude-desktop", promptSource "sdk", turnOrigin "human" (the
    caller has checked origin.kind "human"), and only with desktop_host_proven() read in the hook (desktop)."""
    return (desktop is True and v.get("entrypoint") in DESKTOP_HOSTS and v.get("promptSource") == "sdk"
            and v.get("turnOrigin") == "human")


def _host_typed(v, host=None):
    """XLI-489: a proven person host's own typed line (the Code tab, captured 2.1.332: entrypoint "claude-desktop",
    promptSource "sdk", origin human, turnOrigin "human"; the VS Code panel the same with "claude-vscode"), only where
    the prompt hook proved that host from the process table (host). The caller checks origin.kind "human"."""
    ep = {"desktop": "claude-desktop", "vscode": "claude-vscode"}.get(host)
    return ep is not None and v.get("entrypoint") == ep and v.get("promptSource") == "sdk" and v.get("turnOrigin") == "human"


def _person_origin(v, desktop=False, host=None):
    """Addendum 6 N1: True only when Claude Code marked the entry as the person's own: origin.kind "human" and
    promptSource "typed" or "queued", or (XLI-420) the desktop Code tab's typed line when the hook proved the desktop
    app from the process table (desktop). A headless `claude -p` prompt (stamped or not), a task notification or a peer
    message ("system"), or an entry without these fields (an older Claude Code) is refused: fail closed."""
    o = v.get("origin")
    return isinstance(o, dict) and o.get("kind") == "human" and (v.get("promptSource") in ("typed", "queued")
                                                                  or _desktop_typed(v, desktop) or _host_typed(v, host))


NOT_PERSON_LINE = ("Not done: Claude Code did not mark that prompt as typed by you (a headless run or an older Claude "
                   "Code), so datastash did nothing. If you typed it, update Claude Code and type it again.")


def _typed_used_path(sid):
    return os.path.join(STATE, f"status-typed-{sid}.json")


PROMPT_ID_RE = r"[A-Za-z0-9][A-Za-z0-9\-]{7,63}"


class _Shape(tuple):
    """(session id, transcript path, prompt id), with the hook's own cwd beside it (a folder's first session)."""

    def __new__(cls, items, cwd=None):
        t = super().__new__(cls, items)
        t.cwd = cwd if isinstance(cwd, str) else None
        return t


def hook_shape(inp):
    """(session id, transcript path, prompt id) when the input has the real UserPromptSubmit hook's shape, else None.
    Shape alone proves nothing (an AI can type any JSON); the checker below proves the prompt was typed."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "UserPromptSubmit":
        return None
    sid, tp, pid = inp.get("session_id"), inp.get("transcript_path"), inp.get("prompt_id")
    if not isinstance(pid, str) or not re.fullmatch(PROMPT_ID_RE, pid) or not _transcript_ok(tp, sid, must_exist=False, cwd=inp.get("cwd")):
        return None
    return _Shape((sid, os.path.realpath(tp), pid), inp.get("cwd"))


def _said_turns(entries, end, most=4):
    """What the assistant said in each of the last few turns before entries[end] (nearest first)."""
    turns, cur = [], []
    for e in reversed(entries[:end]):
        if _typed_text(e) is not None:
            turns.append("\n".join(cur))
            cur = []
            if len(turns) >= most:
                break
            continue
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            msg = e.get("message") if isinstance(e.get("message"), dict) else {}
            cur = [x for x in _texts(msg.get("content")) if isinstance(x, str)] + cur
    if cur and len(turns) < most:
        turns.append("\n".join(cur))
    return turns


def _midturn_typed(v, prompt):
    """XLI-430: a line the person typed while a tool call was running. Claude Code 2.1.332 gives the prompt hook the
    RUNNING turn's prompt id and, once that call ends, writes the line as a "queued_command" attachment (no user entry):
    the person's own only with origin.kind "human", humanTurn, commandMode "prompt", exactly this text, and a terminal
    host (entrypoint "cli" or "claude-vscode"; the desktop app and `claude -p` never)."""
    a = v.get("attachment") if v.get("type") == "attachment" and not v.get("isSidechain") else None
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
        return False
    o = a.get("origin")
    return (isinstance(o, dict) and o.get("kind") == "human" and a.get("humanTurn") is True
            and isinstance(a.get("prompt"), str) and a["prompt"].strip() == prompt.strip()
            and v.get("entrypoint") in MIDTURN_HOSTS and isinstance(a.get("source_uuid"), str)
            and not _marked_not_typed(a) and not _marked_not_typed(v))


# XLI-432: the marks Claude Code 2.1.332 writes on a queued line that the person did not type in this session (its
# queued_command writer: promptRewritten, fromConnector, fromAnotherSession, verifiedSlackHumanTurn, textNotTyped,
# hostsOwnTurn; the user entry carries fromConnector, fromAnotherSession and promptRewritten too). humanTurn can still be
# set beside several of them, so any one of them (or isMeta) refuses the line: fail closed.
NOT_TYPED_MARKS = ("fromAnotherSession", "textNotTyped", "fromConnector", "hostsOwnTurn", "promptRewritten",
                   "verifiedSlackHumanTurn", "isMeta")


def _marked_not_typed(d):
    """True when the entry (or its attachment) carries any of Claude Code's not-typed-here marks with a value other
    than false or null."""
    return isinstance(d, dict) and any(d.get(k) not in (None, False) for k in NOT_TYPED_MARKS)


MIDTURN_HOSTS = ("cli", "claude-vscode")


def typed_id(v):
    """The id a typed entry is used up under: its own prompt id, or a mid-turn line's own command id."""
    a = v.get("attachment") if isinstance(v, dict) else None
    if isinstance(a, dict) and isinstance(a.get("source_uuid"), str):
        return "q:" + a["source_uuid"]
    return v.get("promptId") if isinstance(v, dict) and isinstance(v.get("promptId"), str) else None


def find_typed(tp, pid, prompt, at=None, desktop=False, midturn=False, host=None):
    """(entry, the assistant's last turns before it) when the session transcript holds the person's typed entry for
    this prompt id with exactly this text, else None; "not person" when that entry is there but Claude Code did not mark
    it as typed by a person (N1: `claude -p`, a notification, or no origin fields). Claude Code writes the entry right
    after the prompt hooks ran; a tool call can't make one (short of rewriting the file)."""
    entries = _jsonl_tail(tp, 1024 * 1024)
    for i in range(len(entries) - 1, -1, -1):
        v = entries[i]
        t = _typed_text(v)
        if t is None or v.get("promptId") != pid:
            continue
        if t.strip() != prompt.strip():
            if at is None:
                return None
            break  # XLI-430: a busy session gives the hook the running turn's prompt id: look for the queued line below
        if not _person_origin(v, desktop, host):
            return "not person"
        if _marked_not_typed(v):  # XLI-432 (1.0.37 review MEDIUM-B): the marks count on the hook's own prompt id too
            return "not person"
        return v, _said_turns(entries, i)
    if at is None:
        return None
    # 1.0.18 (real e2e, 11-25): a prompt the person typed while Claude Code was busy (a task notification's turn) is
    # written as "queued" under another prompt id than the hook was given. Only such an entry, with exactly this text,
    # the person's own origin, written within seconds of the hook, and never used before, counts for it.
    for i in range(len(entries) - 1, -1, -1):
        v = entries[i]
        if midturn and _midturn_typed(v, prompt):  # XLI-430: only where the hook proved a terminal Claude Code
            w = _when(v.get("timestamp"))  # the time the person pressed Enter (written once the running call ended)
            if w is not None and -5 <= w - at <= 30:
                return v, _said_turns(entries, i)
            continue
        t = _typed_text(v)
        if t is None or t.strip() != prompt.strip() or v.get("promptSource") != "queued" or not _person_origin(v):
            continue
        if _marked_not_typed(v):  # XLI-432: a queued line Claude Code marks as not typed here
            continue
        w = _when(v.get("timestamp"))
        if w is None or not (-5 <= w - at <= 30):
            continue
        return v, _said_turns(entries, i)
    return None


def _pending_path(pid):
    return os.path.join(STATE, f"status-pending-{pid}.json")


def _outcome_path(sid):
    return os.path.join(STATE, f"status-outcome-{sid}.json")


def add_outcome(sid, line):
    try:
        rec = read_json(_outcome_path(sid), {})
        lines = rec.get("lines") if isinstance(rec.get("lines"), list) else []
        write_private(_outcome_path(sid), json.dumps({"lines": (lines + [line])[-10:]}))
    except OSError:
        pass


def drop_outcome(sid, line):
    """XLI-488: take one waiting line out of this session's outcome (a later step made it out of date)."""
    try:
        rec = read_json(_outcome_path(sid), None)
        lines = rec.get("lines") if isinstance(rec, dict) and isinstance(rec.get("lines"), list) else None
        if not lines or line not in lines:
            return
        left = [x for x in lines if x != line]
        if left:
            write_private(_outcome_path(sid), json.dumps({"lines": left}))
        else:
            _drop(_outcome_path(sid))
    except OSError:
        pass


def take_step_outcomes(sid):
    """XLI-430: the lines a finished sign-in step left for this session, once (a file check first: cheap on every tool
    call), and only once no step of this session is still running."""
    if not os.path.exists(_outcome_path(sid)) or os.path.exists(_step_busy_path(sid)):
        return []
    return take_outcomes(sid)


def take_outcomes(sid):
    """The lines the checker left for this session (a refused phrase), once."""
    if not sid:
        return []
    rec = read_json(_outcome_path(sid), {})
    _drop(_outcome_path(sid))
    return [x for x in (rec.get("lines") or []) if isinstance(x, str)]


def start_check(shape, kind, prompt, data):
    """The prompt hook: hand the person's prompt to the checker (detached), which waits for the typed entry."""
    sid, tp, pid = shape
    if gate_refused(prompt):  # XLI-489: not the person's own typing (headless, SDK, nested, started, argv): nothing starts
        return False
    if os.path.exists(_pending_path(pid)):
        return False
    try:
        ensure_dirs()
        write_private(_pending_path(pid), json.dumps({"kind": kind, "sid": sid, "tp": tp, "pid": pid, "prompt": prompt,
                                                      "at": time.time(), "data": data,
                                                      "desktop": desktop_host_proven(),  # XLI-420: read in the hook
                                                      # XLI-489: the person host the process table proves (read in the
                                                      # hook); its own line counts only for the two opt-outs
                                                      "host": person_host(),
                                                      # XLI-430: a sign-in line typed while a tool call runs; XLI-489:
                                                      # every setting phrase, on and off, the same way
                                                      "midturn": (kind in LOGIN_STEP_KINDS[:2] or kind in TYPED_WAIT_KINDS)
                                                      and terminal_host_proven(),
                                                      "cwd": getattr(shape, "cwd", None),
                                                      "session": session_pin_now()}))  # XLI-669: what the checker works as
        # XLI-495 L1 (XLI-489): the sign-in turn's mark (no status reminder) is written by the checker once it found the
        # person's typed line, never here: a made-up hook input can no longer silence a turn's reminder
        spawn_detached([sys.executable, os.path.abspath(__file__), "status-verify", pid], CONF)
        return True
    except OSError:
        _drop(_pending_path(pid))
        return False


def cmd_status_verify(args):
    """The checker (below); the session it carried ends with it (XLI-669)."""
    try:
        return _status_verify(args)
    finally:
        if len(args) == 1 and re.fullmatch(PROMPT_ID_RE, args[0]) \
                and (read_json(_pending_path(args[0]), None) or {}).get("kind") == HELD_KIND:
            _drop(_pending_path(args[0]))  # XLI-1131 R2: a held yes stays pending until send_held_yes returned
        carry_session(None)


def _status_verify(args):
    """Internal (started by the prompt hook, detached): act on the person's phrase only once the session transcript
    shows it as their own typed entry for that prompt id (used once, recent). Otherwise nothing happens. XLI-337: the
    keep phrase (turns keeping on). "leave <name> off" is recorded by the prompt hook itself (a blocked prompt is never
    written to the transcript)."""
    if len(args) != 1 or not re.fullmatch(PROMPT_ID_RE, args[0]):
        return 1
    path = _pending_path(args[0])
    rec = read_json(path, None)
    if not rec or rec.get("pid") != args[0] or not _transcript_ok(rec.get("tp"), rec.get("sid"), must_exist=False,
                                                                                  cwd=rec.get("cwd")):
        _drop(path)
        return 0
    carry_session(rec.get("session"))  # XLI-669 (b): the session that typed it, never this job's own folder
    if rec.get("kind") in LOGIN_STEP_KINDS:
        return login_step_verify(rec, path)  # card 1: the email sign-in and the install and uninstall on that login
    if rec.get("kind") in PERSON_SETTING_KINDS:
        return typed_setting_verify(rec, path, PERSON_SETTING_KINDS[rec["kind"]])  # XLI-489: each setting's off too
    deadline = time.time() + (HELD_VERIFY_WAIT if rec.get("kind") == HELD_KIND else VERIFY_WAIT)  # XLI-1301: a mid-turn yes comes late
    found, seen = None, None
    while found is None and time.time() < deadline:
        try:
            st = os.stat(rec["tp"])
            key = (st.st_size, st.st_mtime_ns)
        except OSError:
            key = None
        if key is not None and key != seen and _transcript_ok(rec["tp"], rec["sid"]):  # XLI-1301: parse only on change
            seen = key
            found = find_user_turn(rec["tp"], rec["pid"], rec["prompt"], at=rec.get("at"), sid=rec["sid"]) if rec.get("kind") == HELD_KIND \
                else find_typed(rec["tp"], rec["pid"], rec["prompt"], at=rec.get("at"), desktop=rec.get("desktop") is True)
        if found is None:
            time.sleep(0.2)
    if rec.get("kind") != HELD_KIND:  # XLI-1131 R2: cmd_status_verify drops a held yes once it was answered
        _drop(path)
    sid = rec["sid"]
    if found is None or found == "not person":
        log("status", f"verify: {'not marked as typed by a person' if found else 'no typed entry'} for {rec.get('kind')}")
        if found:  # one line, in case it really was the person (Addendum 6 N1); XLI-489: on a person host, where it works
            add_outcome(sid, _plain_typed(HOST_LATER_LINE) if rec.get("host") else NOT_PERSON_LINE)
        elif rec.get("kind") == HELD_KIND:
            add_outcome(sid, HELD_UNCONFIRMED_LINE)  # XLI-1301: a yes that cannot be confirmed says so
        return 0
    v, _turns = found
    t = _when(v.get("timestamp"))
    used = read_json(_typed_used_path(sid), {}).get("ids")
    used = used if isinstance(used, list) else []
    tid = typed_id(v)
    queued = isinstance(tid, str) and tid.startswith("q:")  # XLI-1301: a mid-turn line is used up by its own id only
    own_pid = tid if queued else (v.get("promptId") if isinstance(v.get("promptId"), str) else rec["pid"])
    if t is None or not (-60 <= t - rec["at"] <= TYPED_FRESH) or (rec["pid"] in used and not queued) or own_pid in used:
        log("status", "verify: stale or used entry")
        if rec.get("kind") == HELD_KIND:
            add_outcome(sid, HELD_UNCONFIRMED_LINE)
        return 0
    try:
        write_private(_typed_used_path(sid), json.dumps({"ids": (used + sorted({own_pid} if queued else {rec["pid"], own_pid}))[-50:]}))
    except OSError:
        return 0
    typed = {"pid": rec["pid"], "prompt": rec["prompt"], "typed_at": int(t * 1000)}  # x-live #519: the sync typed proof
    try:
        if rec.get("kind") == "keep":
            record_keep_all(True, "typed")
        elif rec.get("kind") in ("sync", "chats"):
            onboard_verified(rec["kind"], sid, typed)  # 1.0.18: only on the person's own typed "datastash sync" / "save my sessions"
        elif rec.get("kind") == "lookup":
            lookup_setup(rec.get("data") or {}, sid)  # XLI-308: only on the person's own typed "do K"
        elif rec.get("kind") == "standing_on":
            set_standing_yes(True)  # XLI-375 P2: only on the person's own typed "turn on the standing yes"
        elif rec.get("kind") == "timers_on":
            set_timers(True, "typed")  # 1.0.18: only on the person's own typed "turn on timers"
            grant_typed("timers", sid, typed)  # opens the one sync timers_on call, with the typed proof
        elif rec.get("kind") in ("add", "back_on"):
            for line in install_answer(rec.get("kind"), rec.get("data") or {}):  # XLI-328: the person's own typed words
                add_outcome(sid, line)
        elif rec.get("kind") == "answer":
            for line in send_typed_answer(rec, v):  # XLI-310 item 2: only the person's own typed answer
                add_outcome(sid, line)
        elif rec.get("kind") == "undo_default":
            for line in send_typed_answer(rec, v, undo=True):  # XLI-388: only the person's own typed "undo N"
                add_outcome(sid, line)
        elif rec.get("kind") == "dismiss":
            for line in send_typed_clear(rec, v):  # XLI-517: only the person's own typed "clear N"
                add_outcome(sid, line)
        elif rec.get("kind") in FILES_KINDS:
            for line in send_files_answer(rec, v):  # XLI-536: only the person's own typed files yes here / files no / off here
                add_outcome(sid, line)
        elif rec.get("kind") == HELD_KIND:
            for line in send_held_yes(rec, v):  # XLI-1131: only the person's own typed yes / yes CODE to a held step
                add_outcome(sid, line)
        elif rec.get("kind") in DDS_DELIVER_KINDS:
            for line in send_dds_delivery(rec, typed):  # XLI-439: only the person's own typed DDS update here only / also ...
                add_outcome(sid, line)
        elif rec.get("kind") in EST_ONOFF_KINDS:
            for line in send_estimates_choice(rec, typed):  # XLI-426: only the person's own typed DDS estimates on / off
                add_outcome(sid, line)
        elif rec.get("kind") == EST_RECALC_KIND:
            for line in est_recalc_typed(rec):  # XLI-428: only the person's own typed DDS estimate recalc [since DATE]
                add_outcome(sid, line)
        elif rec.get("kind") in AB_KINDS:
            for line in ab_typed(rec):  # XLI-501: only the person's own typed dds off for a day / dds on
                add_outcome(sid, line)
        elif rec.get("kind") == IMPLEMENT_KIND:  # XLI-503: only the person's own typed "datastash implement"
            agent = (rec.get("data") or {}).get("agent")
            grant_typed(IMPLEMENT_KIND, sid, dict(typed, agent=agent if isinstance(agent, str) else None))
        elif rec.get("kind") == PERSON_STEP_KIND and person_step_phrase(rec["prompt"]):  # XLI-1269b2: from the typed
            grant_typed(PERSON_STEP_KIND, sid, dict(typed, **person_step_phrase(rec["prompt"])))  # prompt, not the file
    except OSError:
        return 0
    return 0


def js_json(s):
    """A string as Node's JSON.stringify writes it (the server signs the sha256 of exactly these bytes): quote and
    backslash escaped, \\b \\f \\n \\r \\t, other control characters and lone surrogates as lowercase \\uXXXX,
    everything else (non-ASCII, U+2028, DEL) as it is."""
    out, i = ['"'], 0
    short = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    while i < len(s):
        ch, o = s[i], ord(s[i])
        if ch in short:
            out.append(short[ch])
        elif o < 0x20:
            out.append("\\u%04x" % o)
        elif 0xD800 <= o <= 0xDBFF and i + 1 < len(s) and 0xDC00 <= ord(s[i + 1]) <= 0xDFFF:
            out.append(chr(0x10000 + ((o - 0xD800) << 10) + (ord(s[i + 1]) - 0xDC00)))  # a pair: one character
            i += 1
        elif 0xD800 <= o <= 0xDFFF:
            out.append("\\u%04x" % o)
        else:
            out.append(ch)
        i += 1
    return "".join(out) + '"'
