# XLI-1430 part B: `dds kit` / `datastash kit [update]`, the PT kit from the free dds service. One GET of
# /api/v1/agent/kit (update: ?have=<the installed release>); every file's sha256 is checked before any is written, else
# nothing is written. The kit goes to PT_BIN (default ~/pt-kit). The installed release's sha256s are kept in
# PT_BIN/.kit-installed.json (as dpkg keeps md5sums): a file the person changed is kept byte for byte and the new copy is
# written beside it as <file>.new, named (dpkg conffile rule). The person's own conf (PT_KIT_CONF) is never written.
# Nothing is sent from this computer but the release it has.
KIT_PATH = "/api/v1/agent/kit"
KIT_SEEN = ".kit-installed.json"
KIT_USAGE = ("Usage: dds kit [update]\n  dds kit installs the PT kit (process-tracking tools) at PT_BIN (default ~/pt-kit);"
             " dds kit update gets only what changed, keeping any file you changed (the new copy as <file>.new).")


def _kit_sha(b):
    return hashlib.sha256(b).hexdigest()


def _kit_ok(f):
    p = f.get("path") if isinstance(f, dict) else None
    return (isinstance(p, str) and p and not os.path.isabs(p) and ".." not in p.split("/") and p != KIT_SEEN
            and isinstance(f.get("content"), str) and re.fullmatch(r"[0-7]{3,4}", str(f.get("mode"))) is not None
            and _kit_sha(f["content"].encode("utf-8")) == f.get("sha256"))


def _kit_read(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _kit_write(path, data, mode):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def cmd_kit(args):
    """`dds kit` (first install) and `dds kit update`: fetch once, check every sha256, write, keep what the person changed."""
    if args not in ([], ["update"]):
        print(KIT_USAGE)
        return 0 if args and args[0] in ("-h", "--help", "help") else 1
    if not signed_in():
        print("Sign in first: type dds sync, then dds kit again.")
        return 1
    root = os.path.abspath(os.path.expanduser(os.environ.get("PT_BIN") or "~/pt-kit"))
    try:
        seen = json.loads((_kit_read(os.path.join(root, KIT_SEEN)) or b"{}").decode("utf-8"))
    except ValueError:
        seen = {}
    had = seen.get("files") if isinstance(seen.get("files"), dict) else {}
    have = seen.get("release") if args and isinstance(seen.get("release"), str) else None
    try:  # the computer's sign-in, as the other parts' calls (http() adds it): no key code in a part
        call = ComputerCall(session_here(), this_session()["sid"])
        r = api_json("GET", KIT_PATH + ("?" + urllib.parse.urlencode({"have": have}) if have else ""), call, timeout=60)
    except ApiError as e:
        print(f"The kit did not come back (HTTP {e.status}): {e.body.get('message') or e.body.get('error') or 'no detail'}")
        return 1
    except (OSError, ValueError):
        print("The kit did not come back: no answer from datastash. Try again shortly.")
        return 1
    if not isinstance(r, dict) or not r.get("release"):
        print((r.get("message") if isinstance(r, dict) else None) or "no kit yet")
        return 0
    files = r.get("files") if isinstance(r.get("files"), list) else []
    bad = [str(f.get("path") if isinstance(f, dict) else f) for f in files if not _kit_ok(f)]
    if bad:
        print(f"Nothing written: the sha256 does not match for {', '.join(bad)}.")
        return 1
    conf = os.path.realpath(os.path.expanduser(os.environ["PT_KIT_CONF"])) if os.environ.get("PT_KIT_CONF") else None
    kept = []
    for f in files:
        dest = os.path.join(root, f["path"])
        cur = _kit_read(dest)
        mine = cur is not None and _kit_sha(cur) not in (had.get(f["path"]), f["sha256"])
        if mine or (conf == os.path.realpath(dest) and cur is not None):
            kept.append(f["path"])
            dest += ".new"
        _kit_write(dest, f["content"].encode("utf-8"), int(str(f["mode"]), 8))
        had[f["path"]] = f["sha256"]
    for p in r.get("removed") or []:
        if not isinstance(p, str) or p not in had:
            continue
        cur = _kit_read(os.path.join(root, p))
        if cur is not None and _kit_sha(cur) == had[p]:
            os.remove(os.path.join(root, p))
        elif cur is not None:
            print(f"Kept {p}: you changed it, and the kit no longer has it.")
        del had[p]
    _kit_write(os.path.join(root, KIT_SEEN), json.dumps({"release": r["release"], "files": had}, sort_keys=True).encode(), 0o600)
    print(f"PT kit {r['release']} at {root}: {len(files)} file(s) written" + (", nothing changed." if not files else "."))
    for p in kept:
        print(f"Kept your changed {p}; the new copy is {p}.new.")
    return 0
