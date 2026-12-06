"""The one way a test reads the plugin script's text or AST (XLI-736, split step H0).

The script is plugins/datastash/scripts/datastash. Once the split starts, some of its code lives in part files,
scripts/parts/<name>.py, listed one name per line in scripts/parts/MANIFEST, and the main file loads each part with a
line that is exactly `_part("<name>")` at the place the code used to be. A test that reads the script by path would then
read less than the whole program, so every new test that needs the script's text or AST uses these helpers:

- plugin_files(root=None): the main script, then each listed part file in MANIFEST order (no MANIFEST: the main script).
- plugin_source(root=None): the whole program as one text: the main script with each part's text pasted back in place of
  its `_part("<name>")` line (no MANIFEST and no such line: the main script's text, byte for byte).
- plugin_trees(root=None): [(path, ast.parse(text, filename=path))] for every file of plugin_files(), so a "nothing calls
  X" test walks the main file and every part.

root is the repository folder (the one holding plugins/datastash); None means this repository, found from this file's
own path, so the helpers work from any working folder. A mismatch between MANIFEST, the `_part` lines and the part files
raises PluginSourceError, so a test never silently reads less than the whole program. Pure standard library: the script
is never imported, and importing this module does nothing but define these names."""
import ast
import os
import re

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NAME = r"[A-Za-z0-9_-]+"
_PART_LINE = re.compile(r'_part\("(' + _NAME + r')"\)')


class PluginSourceError(Exception):
    """MANIFEST, the `_part("<name>")` lines and the part files do not agree."""


def _paths(root):
    plugin = os.path.join(os.path.abspath(_REPO if root is None else root), "plugins", "datastash")
    scripts = os.path.join(plugin, "scripts")
    return os.path.join(scripts, "datastash"), os.path.join(scripts, "parts")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _manifest(parts_dir):
    """The part names MANIFEST lists, in order ([] when there is no MANIFEST); blank and # lines are skipped."""
    manifest = os.path.join(parts_dir, "MANIFEST")
    if not os.path.exists(manifest):
        return []
    names = []
    for n, line in enumerate(_read(manifest).splitlines(), 1):
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        if not re.fullmatch(_NAME, name):
            raise PluginSourceError(f"{manifest}:{n}: {name!r} is not a part name")
        if name in names:
            raise PluginSourceError(f"{manifest}:{n}: part {name!r} is listed twice")
        names.append(name)
    return names


def _layout(root):
    """(script path, main text, main lines, {name: line index}, [(name, part path)]) after every agreement check."""
    script, parts_dir = _paths(root)
    text = _read(script)
    names = _manifest(parts_dir)
    lines = text.splitlines(keepends=True)
    at = {}
    for i, line in enumerate(lines):
        m = _PART_LINE.fullmatch(line.strip())
        if not m:
            continue
        name = m.group(1)
        if name in at:
            raise PluginSourceError(f"{script}:{i + 1}: _part({name!r}) appears twice (first at line {at[name] + 1})")
        if name not in names:
            raise PluginSourceError(f"{script}:{i + 1}: _part({name!r}) is not listed in MANIFEST")
        at[name] = i
    parts = []
    for name in names:
        if name not in at:
            raise PluginSourceError(f"MANIFEST lists part {name!r} but {script} has no _part({name!r}) line")
        path = os.path.join(parts_dir, name + ".py")
        if not os.path.isfile(path):
            raise PluginSourceError(f"MANIFEST lists part {name!r} but {path} is missing")
        parts.append((name, path))
    return script, text, lines, at, parts


def plugin_files(root=None):
    """The main script's path, then each listed part file's path in MANIFEST order."""
    script, _text, _lines, _at, parts = _layout(root)
    return [script] + [path for _name, path in parts]


def plugin_source(root=None):
    """The whole program's text: the main script with each part pasted back in place of its _part("<name>") line."""
    _script, text, lines, at, parts = _layout(root)
    if not parts:
        return text
    by_line = {at[name]: _read(path) for name, path in parts}
    return "".join(by_line.get(i, line) for i, line in enumerate(lines))


def plugin_trees(root=None):
    """[(path, ast.parse(text, filename=path))] for every file of plugin_files(), main script first."""
    script, text, _lines, _at, parts = _layout(root)
    trees = [(script, ast.parse(text, filename=script))]
    for _name, path in parts:
        trees.append((path, ast.parse(_read(path), filename=path)))
    return trees
