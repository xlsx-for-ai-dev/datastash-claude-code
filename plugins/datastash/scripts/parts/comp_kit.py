# XLI-1430 part B, XLI-1458: `dds kit` / `datastash kit`, the PT kit from the free dds service. One GET of
# /api/v1/agent/kit; every file's sha256 is checked before any is written, else nothing is written. Each release goes,
# whole, into its own new folder ~/src/pt-kit-<release> (via its own .part folder, then one rename); a folder that
# exists is never written, and PT_BIN and PT_KIT_CONF (an agent's live tools and conf) are never read or written.
# Nothing is sent from this computer.
KIT_PATH = "/api/v1/agent/kit"
KIT_USAGE = ("Usage: dds kit\n  dds kit puts the newest PT kit (process-tracking tools) release in a new folder"
             " ~/src/pt-kit-<release>; it never touches PT_BIN.")


def _kit_sha(b):
    return hashlib.sha256(b).hexdigest()


def _kit_ok(f):
    p = f.get("path") if isinstance(f, dict) else None
    return (isinstance(p, str) and p and not os.path.isabs(p) and ".." not in p.split("/")
            and isinstance(f.get("content"), str) and re.fullmatch(r"[0-7]{3,4}", str(f.get("mode"))) is not None
            and _kit_sha(f["content"].encode("utf-8")) == f.get("sha256"))


def cmd_kit(args):
    """`dds kit`: fetch the newest release once, check every sha256, write it whole into a new ~/src/pt-kit-<release>."""
    if args == ["update"]:
        print("dds kit update is gone: dds kit puts each release in its own folder; run KIT/install --diff PT_BIN"
              " and card what you take.")
        return 1
    if args:
        print(KIT_USAGE)
        return 0 if args[0] in ("-h", "--help", "help") else 1
    if not signed_in():
        print("Sign in first: type dds sync, then dds kit again.")
        return 1
    try:  # the computer's sign-in, as the other parts' calls (http() adds it): no key code in a part
        call = ComputerCall(session_here(), this_session()["sid"])
        r = api_json("GET", KIT_PATH, call, timeout=60)
    except ApiError as e:
        print(f"The kit did not come back (HTTP {e.status}): {e.body.get('message') or e.body.get('error') or 'no detail'}")
        return 1
    except (OSError, ValueError):
        print("The kit did not come back: no answer from datastash. Try again shortly.")
        return 1
    if not isinstance(r, dict) or not r.get("release"):
        print((r.get("message") if isinstance(r, dict) else None) or "no kit yet")
        return 0
    rel = str(r["release"])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", rel):  # x-live kit-publish.ts RELEASE_RE
        print(f"Nothing written: the release name {rel!r} is not a plain name.")
        return 1
    files = r.get("files") if isinstance(r.get("files"), list) else []
    bad = [str(f.get("path") if isinstance(f, dict) else f) for f in files if not _kit_ok(f)]
    if bad:
        print(f"Nothing written: the sha256 does not match for {', '.join(bad)}.")
        return 1
    kit = os.path.join(os.path.realpath(os.path.expanduser("~")), "src", "pt-kit-" + rel.removeprefix("kit-"))
    part = f"{kit}.part-{os.getpid()}"
    if not os.path.exists(kit):
        for f in files:
            dest = os.path.join(part, f["path"])
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(f["content"].encode("utf-8"))
            os.chmod(dest, int(str(f["mode"]), 8))
        try:
            if os.path.exists(kit):
                raise FileExistsError(kit)
            os.rename(part, kit)
        except OSError:
            shutil.rmtree(part, ignore_errors=True)  # only this run's own .part folder
        else:
            print(f"PT kit {rel} at {kit}: {len(files)} file(s) written.")
            print(f"New agent: read {kit}/INSTALL.md; cp {kit}/pt-kit.conf ~/pt-kit.conf and fill it in, then"
                  f" PT_KIT_CONF=~/pt-kit.conf {kit}/install --check, then {kit}/install --conf ~/pt-kit.conf.")
            print(f"Installed already: {kit}/install --diff PT_BIN (writes nothing); your PT_BIN was not touched.")
            return 0
    print(f"PT kit {rel} is already at {kit}; nothing written.")
    return 0
