# (<plugins>/cache/datastash/datastash/<version>) and removes an old one some time after an update, so a PATH entry
# into a version folder dies with it. The command's folder is the plugin's own bin folder in the datastash folder
# (made by the plugin, kept from tool calls like the rest of that folder, removed with it by the uninstall): one small
# launcher, the same text for every version, plus `dds` beside it (a link to it: the same program, the same words).
# The launcher runs the copy this session loaded (DATASTASH_RUN_ROOT, from the SessionStart line) while that copy is
# whole; once it is gone, the copy Claude Code's installed_plugins.json names (the one a new session would load), else
# the newest whole copy in the same cache folder. That copy's own XLI-506 switch then runs this session's version.
DS_COMMAND_NAMES = ("datastash", "dds")
RUN_ROOT_ENV = "DATASTASH_RUN_ROOT"
FIXED_BIN_NAME = "bin"
FIXED_LAUNCHER_TEXT = r'''#!/usr/bin/env python3
"""The datastash command (and dds, the same program) at one fixed path (XLI-545). Written by the datastash plugin; the
same text for every version. It runs the plugin copy this session loaded while that copy is there, else the copy
Claude Code has installed, so an update that removes the old version folder never takes the command away."""
import importlib.machinery
import importlib.util
import json
import os
import re
import sys


def _vt(v):
    m = re.fullmatch(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})", v) if isinstance(v, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


def _whole(root):
    """A plugin copy that can run: its script is a plain file and its plugin.json names datastash."""
    try:
        if not isinstance(root, str) or not os.path.isabs(root) or not os.path.isfile(os.path.join(root, "scripts", "datastash")):
            return False
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
            return json.load(f).get("name") == "datastash"
    except (OSError, ValueError, AttributeError):
        return False


def _cache_of(root):
    """Claude Code's cache folder of this plugin, when root is a copy in it (<plugins>/cache/datastash/datastash/<v>)."""
    if isinstance(root, str) and os.path.isabs(root) and root.rstrip("/").split("/")[-4:-1] == ["cache", "datastash", "datastash"]:
        return os.path.dirname(root.rstrip("/"))
    return None


def pick(run_root, claude_dir):
    if _whole(run_root):
        return os.path.realpath(run_root)
    cache = _cache_of(run_root) or os.path.join(claude_dir, "plugins", "cache", "datastash", "datastash")
    plugins = os.path.dirname(os.path.dirname(os.path.dirname(cache)))
    found = []
    try:
        with open(os.path.join(plugins, "installed_plugins.json")) as f:
            rows = json.load(f).get("plugins", {}).get("datastash@datastash")
        for r in rows if isinstance(rows, list) else []:
            p = r.get("installPath") if isinstance(r, dict) else None
            v = _vt(r.get("version")) if isinstance(r, dict) else None
            if v and isinstance(p, str) and os.path.dirname(os.path.realpath(p)) == os.path.realpath(cache) and _whole(p):
                found.append((v, os.path.realpath(p)))
    except (OSError, ValueError, AttributeError):
        pass
    if not found:
        try:
            names = os.listdir(cache)
        except OSError:
            names = []
        found = [(_vt(n), os.path.join(os.path.realpath(cache), n)) for n in names
                 if _vt(n) and _whole(os.path.join(cache, n))]
    return max(found)[1] if found else None


# @claude_folder@


def claude_dirs():
    """XLI-645: Claude Code's config folders to look in: this account's (claude_folder), then ~/.claude."""
    home = os.path.join(os.path.expanduser("~"), ".claude")
    d = claude_folder(os.path.expanduser("~"))[0]
    return [d, home] if d != home else [home]


def find_root():
    """The copy to run: DATASTASH_RUN_ROOT while whole, else the copy in this account's config folder, else ~/.claude's."""
    run_root = os.environ.get("DATASTASH_RUN_ROOT")
    for d in claude_dirs():
        root = pick(run_root, d)
        if root is not None:
            return root
    return None


def main():
    root = find_root()
    if root is None:
        sys.stderr.write("datastash: the plugin is not installed on this computer. Type dds install in Claude Code.\n")
        return 127
    pr = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if pr and not _whole(pr):
        os.environ["CLAUDE_PLUGIN_ROOT"] = root  # the copy that root named is gone: the one that runs now
    src = os.path.join(root, "scripts", "datastash")
    loader = importlib.machinery.SourceFileLoader("datastash_cli", src)
    spec = importlib.util.spec_from_file_location("datastash_cli", src, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["datastash_cli"] = mod
    loader.exec_module(mod)
    return mod.main()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
'''.replace("# @claude_folder@\n", CLAUDE_FOLDER_SRC)  # XLI-645: the one claude_folder text, word for word


def fixed_command_dir():
    """The datastash command's fixed folder (XLI-545)."""
    return os.path.join(CONF, FIXED_BIN_NAME)


def fixed_command_files():
    """The real paths of the fixed command (datastash, and dds, which links to it), as they are on disk now."""
    out = set()
    for n in DS_COMMAND_NAMES:
        p = os.path.join(fixed_command_dir(), n)
        if os.path.isfile(p):
            out.add(os.path.realpath(p))
    return out


def ensure_fixed_command():
    """XLI-545: the fixed folder holds the launcher (FIXED_LAUNCHER_TEXT, mode 700) and `dds` linking to it; written
    only when missing or different. Returns the folder, or None when it can't be made (the caller falls back to this
    copy's own folder). Never raises."""
    try:
        ensure_dirs()
        d = fixed_command_dir()
        if os.path.islink(d) or (os.path.exists(d) and not os.path.isdir(d)):
            return None  # never through a link or over a file
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        main_cmd = os.path.join(d, "datastash")
        try:
            with open(main_cmd) as f:
                same = f.read() == FIXED_LAUNCHER_TEXT and not os.path.islink(main_cmd)
        except OSError:
            same = False
        if not same:
            write_private(main_cmd, FIXED_LAUNCHER_TEXT)
        os.chmod(main_cmd, 0o700)
        dds = os.path.join(d, "dds")
        if not (os.path.islink(dds) and os.readlink(dds) == "datastash"):
            tmp = os.path.join(d, f".dds.{os.getpid()}.tmp")
            if os.path.lexists(tmp):
                os.unlink(tmp)
            os.symlink("datastash", tmp)
            os.replace(tmp, dds)
        return d
    except Exception:  # noqa: BLE001
        return None
