ROWS_PATH = "/api/v1/agent/rows"
MAP_REFRESH_SECONDS = float(os.environ.get("DATASTASH_MAP_REFRESH_SECONDS", "30"))  # 0: the listener never maps
MAP_MAX_FILE_BYTES = 1_000_000
MAP_MAX_TOTAL_BYTES = 300_000_000  # past this, the remaining files are left out of the map (a very large repo)
MAP_MAX_FILES = 60_000
MAP_MAX_PER_FILE = 400  # names kept from one file
MAP_META_KEY = "~|meta|head"
MAP_KINDS = ("file", "export", "route", "env", "tool", "migration")
MAP_FIELDS = ("path", "line", "kind", "name", "purpose")
MAP_UPSERT_CHUNK = 2000
MAP_DELETE_CHUNK = 1000  # ledger_rows_delete takes at most 1,000 keys a call
MAP_PAGE = 5000
MAP_MAX_LINE = 2000  # a longer line (minified, generated, one-line data) is never scanned: every regex stays linear
MAP_BATCH_BYTES = 8_000_000  # file contents are read from git this much at a time, so memory stays low
MAP_BATCH_FILES = 500
MAP_BUILDING = ("The project map of this folder is being built now (plain code, a few seconds on a big project). Try "
                "again in a few seconds, or search the usual way (grep) meanwhile.")
MAP_SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "out", "target", ".next", ".nuxt", ".svelte-kit", "coverage",
                 "__pycache__", ".venv", "venv", ".tox", ".git", "bower_components", ".cache", ".turbo", ".parcel-cache",
                 ".gradle", ".terraform", "site-packages", ".pytest_cache", ".mypy_cache", ".yarn", "jspm_packages"}
MAP_SECRET_EXT = (".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".crt", ".cer", ".der", ".asc", ".gpg")
MAP_SECRET_NAMES = {".npmrc", ".netrc", ".pypirc", ".htpasswd", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
MAP_LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "cargo.lock", "poetry.lock", "gemfile.lock",
                  "composer.lock", "go.sum", "pipfile.lock", "bun.lockb", "uv.lock"}
MAP_BINARY_EXT = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "icns", "svg", "tif", "tiff", "psd", "ai", "sketch",
                  "woff", "woff2", "ttf", "otf", "eot", "pdf", "zip", "gz", "tgz", "bz2", "xz", "7z", "rar", "jar",
                  "war", "class", "so", "dylib", "dll", "exe", "bin", "o", "a", "lib", "obj", "pyc", "pyo", "wasm",
                  "mp3", "mp4", "mov", "wav", "ogg", "webm", "avi", "flac", "m4a", "xlsx", "xls", "xlsm", "docx", "doc",
                  "pptx", "ppt", "db", "sqlite", "sqlite3", "parquet", "pkl", "npy", "npz", "h5", "onnx", "pt", "map",
                  "snap", "lock"}
MAP_TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "__mocks__", "fixtures", "testdata"}
MAP_JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")
MAP_CLIENTS = {"axios", "http", "https", "request", "req", "res", "superagent", "got", "ky", "client", "httpclient",
               "fetcher", "cy", "agent", "$http", "wretch", "this", "map", "cache", "params", "headers", "searchparams",
               "url", "storage", "localstorage", "sessionstorage", "store", "config", "env", "redis", "session"}
_MAP_DIRECTIVE = re.compile(r"^(eslint|@ts-|prettier|jshint|jscs|istanbul|c8 |global |copyright|\(c\)|spdx|-\*-|vim:|"
                            r"frozen_string_literal|(?:-\*- )?(?:en)?coding[:=]|@flow|@format|@jsx|@license|license|"
                            r"all rights|pylint|noqa|type: ?ignore|mypy|nolint|go:build|\+build|biome-ignore|deno-)", re.I)
_MAP_TOKEN = re.compile(r"(?=[A-Za-z0-9_\-+/=]*\d)[A-Za-z0-9_\-+/=]{24,}|[A-Za-z0-9_\-+/=]{40,}")
_MAP_SENT = re.compile(r"(.+?[.!?])(?:\s|$)")
_MAP_JS_EXPORT = re.compile(r"^export\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
                            r"(function\*?|const|let|var|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)", re.M)
_MAP_CJS_EXPORT = re.compile(r"^(?:module\.)?exports\.([A-Za-z_$][\w$]*)\s*=", re.M)
_MAP_PY_EXPORT = re.compile(r"^(?:async\s+)?(def|class)\s+([A-Za-z]\w*)", re.M)
_MAP_GO_EXPORT = re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?|type\s+)([A-Z]\w*)", re.M)
_MAP_RS_EXPORT = re.compile(r"^[ \t]*pub(?:\([^)]*\))?\s+(?:async\s+)?(?:unsafe\s+)?(?:fn|struct|enum|trait|type|const|static|mod)"
                            r"\s+([A-Za-z_]\w*)", re.M)
_MAP_RB_EXPORT = re.compile(r"^[ \t]*(?:class|module)\s+([A-Z][\w:]*)|^[ \t]{0,2}def\s+(?:self\.)?([a-z_]\w*[?!]?)", re.M)
_MAP_OO_EXPORT = re.compile(r"^[ \t]*(?:(?:public|export|abstract|final|static|sealed|data|open|internal|partial)\s+)*"
                            r"(?:class|interface|enum|record|object|struct|protocol|trait)\s+([A-Z]\w*)", re.M)
_MAP_PHP_FUNC = re.compile(r"^function\s+([A-Za-z_]\w*)", re.M)
_MAP_JS_ROUTE = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\.(get|post|put|delete|patch|all|head|options)\(\s*"
                           r"(?:(['\"`])(/[^'\"`\s]*)\3|([A-Z][A-Z0-9_]*(?:\.[A-Z][A-Z0-9_]*)?)\s*[,)])")
_MAP_JS_ROUTE_OBJ = re.compile(r"\.route\(\s*\{")
_MAP_ROUTE_METHOD = re.compile(r"\bmethod\s*:\s*\[?\s*['\"]([A-Za-z]+)['\"]")
_MAP_ROUTE_URL = re.compile(r"\b(?:url|path)\s*:\s*['\"`](/[^'\"`\s]*)['\"`]")
_MAP_CONST_PATH = re.compile(r"\b(?:export\s+)?const\s+([A-Z][A-Z0-9_]*)\s*(?::\s*[\w<>]+\s*)?=\s*['\"`](/[^'\"`\s]*)['\"`]")
_MAP_PY_ROUTE = re.compile(r"^[ \t]*@\s*[\w.]+\.route\(\s*['\"]([^'\"]+)['\"]([^\n]*)", re.M)
_MAP_PY_VERB = re.compile(r"^[ \t]*@\s*[\w.]+\.(get|post|put|delete|patch|head|options|websocket)\(\s*['\"]([^'\"]+)['\"]", re.M)
_MAP_RB_ROUTE = re.compile(r"^[ \t]*(get|post|put|patch|delete|match)\s+\(?\s*['\"]([^'\"]+)['\"]", re.M)
_MAP_RB_RES = re.compile(r"^[ \t]*(resources|resource)\s+:(\w+)", re.M)
_MAP_RB_ROOT = re.compile(r"^[ \t]*root\b", re.M)
_MAP_NEXT_VERB = re.compile(r"^export\s+(?:async\s+function|function|const|let)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b", re.M)
_MAP_ENV = [re.compile(p) for p in (
    r"process\.env\.([A-Za-z_][A-Za-z0-9_]*)",
    r"process\.env\[\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*\]",
    r"import\.meta\.env\.([A-Za-z_][A-Za-z0-9_]*)",
    r"os\.environ\[\s*['\"]([A-Za-z_]\w*)['\"]\s*\]",
    r"os\.environ\.(?:get|setdefault|pop)\(\s*['\"]([A-Za-z_]\w*)['\"]",
    r"\bENV(?:\.fetch\(\s*|\[\s*)['\"]([A-Za-z_]\w*)['\"]",
    r"\b[A-Za-z_]*[Ee]nv[A-Za-z_]*\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]",
    r"\benv\.get\(\s*['\"]([A-Z][A-Z0-9_]*)['\"]",
    r"\benv::var(?:_os)?\(\s*\"(\w+)\"",
    r"\benv!\(\s*\"(\w+)\"")]
_MAP_TOOL = [re.compile(p) for p in (
    r"\.(?:tool|registerTool|addTool)\(\s*['\"`]([A-Za-z][\w.\-]*)['\"`]",
    r"\b[A-Z][A-Z0-9_]*TOOL(?:_NAME)?\s*(?::\s*\w+\s*)?=\s*['\"]([a-z][a-z0-9_\-]*)['\"]")]
_MAP_TOOL_LIT = re.compile(r"(?:\bname|['\"]name['\"])\s*:\s*['\"]([a-z][a-z0-9]*_[a-z0-9_]+)['\"]")
_MAP_PY_TOOL = re.compile(r"^[ \t]*@\s*[\w.]*\.tool\(([^\n]*)", re.M)


def map_skip(path):
    """True for a path the map never takes: secrets, dependencies, build output, lock files and binaries."""
    low = path.lower().split("/")
    base = low[-1]
    if any(p in MAP_SKIP_DIRS for p in low[:-1]) or any("secret" in p for p in low):
        return True
    if base.startswith(".env") or base.endswith(".env") or base.endswith(MAP_SECRET_EXT) or base in MAP_SECRET_NAMES \
            or base.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credential")):
        return True
    if base in MAP_LOCK_FILES or base.endswith((".min.js", ".min.css")):
        return True
    return "." in base and base.rsplit(".", 1)[1] in MAP_BINARY_EXT


def _map_is_test(path):
    low = path.lower()
    parts = low.split("/")
    return any(p in MAP_TEST_DIRS for p in parts[:-1]) or re.search(r"[._-](test|spec)s?\.[a-z]+$|^test_", parts[-1]) is not None


def _map_sentence(text, path=""):
    text = re.sub(r"\s+", " ", text[:MAP_MAX_LINE]).strip()  # cut first: the sentence regex is slow on long text
    base = path.rsplit("/", 1)[-1]
    if base:
        text = re.sub(r"^\S*" + re.escape(base) + r"\s*(?:[—–:-]+\s*)?", "", text)
    m = _MAP_SENT.search(text)
    s = _MAP_TOKEN.sub("…", m.group(1) if m else text)  # a word that looks like a token or key is cut
    return _clean(s, 200)


def _map_comment_lines(lines):
    """The text of the first comment block of these lines (directive and license lines left out), or []."""
    buf, block = [], False
    for raw in lines:
        s = raw.strip()
        if block:
            end = "*/" in s or "-->" in s
            s = re.sub(r"^\*+", "", s.split("*/")[0].split("-->")[0]).strip()
            if s and not _MAP_DIRECTIVE.match(s):
                buf.append(s)
            elif not s and buf:
                return buf
            if end:
                block = False
                if buf:
                    return buf
            continue
        if not s or s.startswith("#!") or s.rstrip(";") in ('"use strict"', "'use strict'", '"use client"', "'use client'",
                                                           '"use server"', "'use server'", "<?php"):
            if buf and not s:
                return buf
            continue
        m = re.match(r"^(/\*+!?|<!--)", s)
        if m:
            block = True
            rest = s[m.end():]
            end = "*/" in rest or "-->" in rest
            rest = rest.split("*/")[0].split("-->")[0].strip()
            if rest and not _MAP_DIRECTIVE.match(rest):
                buf.append(rest)
            if end:
                block = False
                if buf:
                    return buf
            continue
        m = re.match(r"^(//+!?|#+(?![\[!{]|include|define|if|import|pragma)|--+|;+)", s)
        if m:
            rest = s[m.end():].strip()
            if rest and not _MAP_DIRECTIVE.match(rest):
                buf.append(rest)
            elif not rest and buf:
                return buf
            continue
        return buf
    return buf


def _map_docstring(lines, i):
    """The docstring that starts at lines[i] (a Python triple-quoted string), or ''."""
    if i >= len(lines):
        return ""
    s = lines[i].strip()
    m = re.match(r"^[rRuUbB]?(\"\"\"|''')", s)
    if not m:
        return ""
    q, rest, buf = m.group(1), s[m.end():], []
    for j in range(i, min(len(lines), i + 30)):
        part = rest if j == i else lines[j].strip()
        if q in part:
            buf.append(part.split(q)[0])
            break
        buf.append(part)
        if not part and len(buf) > 1:
            break
    return " ".join(b for b in buf if b)


def map_purpose(path, lines):
    """The file's one-line purpose: its module docstring or first comment (first sentence), a Markdown file's title."""
    low = path.lower()
    if low.endswith((".md", ".markdown", ".rst", ".txt", ".adoc")):
        for raw in lines[:40]:
            s = raw.strip().lstrip("#").strip()
            if s and not set(s) <= set("=-*_~`") and not s.startswith(("<", "[!", "![")):
                return _map_sentence(s)
        return ""
    if low.endswith((".py", ".pyi")):
        for k, raw in enumerate(lines[:40]):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            doc = _map_docstring(lines, k)
            if doc:
                return _map_sentence(doc, path)
            break
    buf = _map_comment_lines(lines[:60])
    return _map_sentence(" ".join(buf), path) if buf else ""


def _map_doc_above(lines, i, py=False):
    """The first sentence of the comment just above line i (0-based), or, for Python, the docstring under it."""
    if py:
        j = i
        while j < len(lines) and j < i + 12 and not lines[j].rstrip().endswith(":"):
            j += 1
        k = j + 1
        while k < len(lines) and not lines[k].strip():
            k += 1
        doc = _map_docstring(lines, k)
        if doc:
            return _map_sentence(doc)
    j = i - 1
    while j >= 0 and lines[j].strip().startswith("@"):
        j -= 1
    if j < 0:
        return ""
    s = lines[j].strip()
    buf = []
    if s.endswith("*/"):
        while j >= 0 and len(buf) < 30:
            t = lines[j].strip()
            buf.append(re.sub(r"^(/\*+|\*/|\*+)", "", t).replace("*/", "").strip())
            if t.startswith("/*"):
                break
            j -= 1
    elif re.match(r"^(//+|#(?![\[!])|--)", s):
        while j >= 0 and len(buf) < 30 and re.match(r"^(//+|#(?![\[!])|--)", lines[j].strip()):
            buf.append(re.sub(r"^(//+|#+|--+)", "", lines[j].strip()).strip())
            j -= 1
    text = " ".join(b for b in reversed(buf) if b and not _MAP_DIRECTIVE.match(b))
    return _map_sentence(text) if text else ""


def _map_next_route(path):
    """(kind, route) for a Next.js file-based route, else None."""
    m = re.search(r"(?:^|/)app/((?:.+/)?)route\.(?:js|ts|mjs|jsx|tsx)$", path)
    if m:
        return "api", _map_next_path(m.group(1))
    m = re.search(r"(?:^|/)app/((?:.+/)?)page\.(?:js|ts|jsx|tsx|mdx)$", path)
    if m:
        return "page", _map_next_path(m.group(1))
    m = re.search(r"(?:^|/)pages/(.+)\.(?:js|ts|jsx|tsx|mjs)$", path)
    if m and not m.group(1).split("/")[-1].startswith("_"):
        return ("pages-api" if m.group(1).startswith("api/") else "page"), _map_next_path(m.group(1))
    return None


def _map_next_path(rel):
    parts = [p for p in rel.strip("/").split("/") if p and not (p.startswith("(") and p.endswith(")")) and not p.startswith("@")]
    if parts and parts[-1] == "index":
        parts.pop()
    return "/" + "/".join(parts)


def _map_migration_name(path):
    parts = path.split("/")
    dirs = [p.lower() for p in parts[:-1]]
    if any(p in ("migrations", "migrate", "migration") for p in dirs) or ("alembic" in dirs and "versions" in dirs):
        if parts[-1].lower() in ("migration.sql", "up.sql", "down.sql") and len(parts) > 1:
            return parts[-2]
        return parts[-1]
    return None


def _map_file(path, src, out, consts, pending):
    """Add this file's entries to out ([path, line, kind, name, purpose])."""
    lines = [x if len(x) <= MAP_MAX_LINE else "" for x in src.splitlines()]
    src = "\n".join(lines)  # lines too long to scan are blanked; every line keeps its number
    purpose = map_purpose(path, lines)
    out.append([path, 1, "file", path.rsplit("/", 1)[-1], purpose])
    mig = _map_migration_name(path)
    if mig is not None:
        out.append([path, 1, "migration", mig, purpose])
    low = path.lower()
    if _map_is_test(path) or low.endswith((".md", ".markdown", ".rst", ".txt", ".json", ".yaml", ".yml", ".toml", ".lock",
                                           ".csv", ".html", ".css", ".scss", ".xml", ".ini", ".cfg", ".adoc")):
        return
    starts = [0]
    for m in re.finditer("\n", src):
        starts.append(m.end())

    def ln(off):
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= off:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    n = [0]

    def add(line, kind, name, doc=""):
        if n[0] < MAP_MAX_PER_FILE and name:
            n[0] += 1
            out.append([path, line, kind, _clean(name, 200), doc])

    py, js, rb = low.endswith((".py", ".pyi")), low.endswith(MAP_JS), low.endswith((".rb", ".rake"))
    # exports
    if js:
        for m in _MAP_JS_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(2), _map_doc_above(lines, k - 1))
        for m in _MAP_CJS_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(1), _map_doc_above(lines, k - 1))
        for m in _MAP_CONST_PATH.finditer(src):
            consts.setdefault(m.group(1), m.group(2))
    elif py:
        for m in _MAP_PY_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(2), _map_doc_above(lines, k - 1, py=True))
    elif low.endswith(".go"):
        for m in _MAP_GO_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(1), _map_doc_above(lines, k - 1))
    elif low.endswith(".rs"):
        for m in _MAP_RS_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(1), _map_doc_above(lines, k - 1))
    elif rb:
        for m in _MAP_RB_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(1) or m.group(2), _map_doc_above(lines, k - 1))
    elif low.endswith((".java", ".kt", ".kts", ".cs", ".swift", ".scala", ".php", ".dart")):
        for m in _MAP_OO_EXPORT.finditer(src):
            k = ln(m.start())
            add(k, "export", m.group(1), _map_doc_above(lines, k - 1))
        if low.endswith(".php"):
            for m in _MAP_PHP_FUNC.finditer(src):
                k = ln(m.start())
                add(k, "export", m.group(1), _map_doc_above(lines, k - 1))
    # routes
    if js:
        for m in _MAP_JS_ROUTE.finditer(src):
            if m.group(1).lower() in MAP_CLIENTS:
                continue
            verb = m.group(2).upper()
            if m.group(4) is not None:
                add(ln(m.start()), "route", f"{verb} {m.group(4)}")
            else:
                pending.append((path, ln(m.start()), verb, m.group(5), n))
        for m in _MAP_JS_ROUTE_OBJ.finditer(src):
            window = src[m.end():m.end() + 600]
            mm, mu = _MAP_ROUTE_METHOD.search(window), _MAP_ROUTE_URL.search(window)
            if mm and mu:
                add(ln(m.start()), "route", f"{mm.group(1).upper()} {mu.group(1)}")
        nx = _map_next_route(path)
        if nx is not None:
            kind, route = nx
            if kind == "api":
                for m in _MAP_NEXT_VERB.finditer(src):
                    add(ln(m.start()), "route", f"{m.group(1)} {route}")
            elif kind == "pages-api":
                add(1, "route", f"ANY {route}")
            else:
                add(1, "route", f"PAGE {route}")
    elif py:
        for m in _MAP_PY_ROUTE.finditer(src):
            meth = re.search(r"methods\s*=\s*[\[(]([^\])]*)", m.group(2))
            verbs = re.findall(r"['\"](\w+)['\"]", meth.group(1)) if meth else ["GET"]
            for v in verbs or ["GET"]:
                add(ln(m.start()), "route", f"{v.upper()} {m.group(1)}")
        for m in _MAP_PY_VERB.finditer(src):
            add(ln(m.start()), "route", f"{m.group(1).upper()} {m.group(2)}")
    elif rb and re.search(r"(?:^|/)config/routes(?:\.rb$|/)", path):
        for m in _MAP_RB_ROUTE.finditer(src):
            p = m.group(2) if m.group(2).startswith("/") else "/" + m.group(2)
            add(ln(m.start()), "route", f"{'ANY' if m.group(1) == 'match' else m.group(1).upper()} {p}")
        for m in _MAP_RB_RES.finditer(src):
            add(ln(m.start()), "route", f"{m.group(1).upper()} /{m.group(2)}")
        for m in _MAP_RB_ROOT.finditer(src):
            add(ln(m.start()), "route", "GET /")
    # env var reads: one entry per name per file, at its first read
    seen = set()
    hits = sorted((m.start(), m.group(1)) for rx in _MAP_ENV for m in rx.finditer(src))
    for off, name in hits:
        if name not in seen:
            seen.add(name)
            add(ln(off), "env", name)
    # MCP tool names
    seen = set()
    for rx in _MAP_TOOL:
        for m in rx.finditer(src):
            if m.group(1) not in seen:
                seen.add(m.group(1))
                add(ln(m.start()), "tool", m.group(1))
    if "inputSchema" in src or "input_schema" in src:
        for m in _MAP_TOOL_LIT.finditer(src):
            if m.group(1) not in seen:
                seen.add(m.group(1))
                add(ln(m.start()), "tool", m.group(1))
    if py:
        for m in _MAP_PY_TOOL.finditer(src):
            k = ln(m.start())
            named = re.search(r"(?:name\s*=\s*)?['\"]([\w\-]+)['\"]", m.group(1))
            name = named.group(1) if named else None
            if name is None:
                for t in lines[k:k + 5]:
                    d = re.match(r"\s*(?:async\s+)?def\s+(\w+)", t)
                    if d:
                        name = d.group(1)
                        break
            if name and name not in seen:
                seen.add(name)
                add(k, "tool", name)


def _map_git(root, args, inp=None, timeout=120):
    try:
        argv, env = git_argv(root, args)
    except ValueError:
        raise OSError("git subcommand not allowed")
    r = subprocess.run(argv, input=inp, capture_output=True, timeout=timeout, env=env)
    if r.returncode != 0:
        raise OSError(f"git {args[0]} failed")
    return r.stdout


def map_repo_name(root):
    """The repo's name: its origin's last path part, else the folder's name."""
    m = re.search(r"([A-Za-z0-9_.\-]+?)(?:\.git)?/?$", _git(root, "remote", "get-url", "origin"))
    return _clean(m.group(1), 64) if m else _project_name(root)


def map_build(root, sha):
    """The map of commit sha of the repo at root: {"repo", "root", "sha", "built_at", "entries"}; each entry is
    [path, line, kind, name, purpose]. Reads only git's own objects (no working-tree file, nothing untracked)."""
    tree = _map_git(root, ["ls-tree", "-r", "-l", "-z", "--full-tree", sha])
    ignored = set(_map_git(root, ["ls-files", "-z", "-ci", "--exclude-standard"]).decode("utf-8", "replace").split("\0"))
    want, total = [], 0
    for item in tree.split(b"\0"):
        meta, _, p = item.partition(b"\t")
        f = meta.split()
        if len(f) < 4 or f[1] != b"blob" or not f[3].isdigit():
            continue
        path, size = p.decode("utf-8", "replace"), int(f[3])
        if size > MAP_MAX_FILE_BYTES or path in ignored or map_skip(path):
            continue
        if len(want) >= MAP_MAX_FILES or total + size > MAP_MAX_TOTAL_BYTES:
            break
        want.append((path, f[2].decode(), size))
        total += size
    entries, consts, pending = [], {}, []
    for batch in _map_batches(want):
        data = _map_git(root, ["cat-file", "--batch"], inp=("\n".join(b for _, b, _s in batch) + "\n").encode(), timeout=300)
        pos = 0
        for path, _blob, _size in batch:
            nl = data.find(b"\n", pos)
            if nl < 0:
                break
            hdr = data[pos:nl].split()
            if len(hdr) < 3 or not hdr[2].isdigit():
                pos = nl + 1
                continue
            size = int(hdr[2])
            body = data[nl + 1:nl + 1 + size]
            pos = nl + 1 + size + 1
            if b"\0" in body[:8000]:
                continue  # binary
            _map_file(path, body.decode("utf-8", "replace"), entries, consts, pending)
        del data
    for path, line, verb, const, n in pending:  # a route whose path is a named constant, from any file
        if n[0] < MAP_MAX_PER_FILE:
            n[0] += 1
            entries.append([path, line, "route", f"{verb} {consts.get(const.split('.')[-1], const)}", ""])
    seen, out = set(), []
    for e in entries:
        k = map_key(e)
        if k not in seen:
            seen.add(k)
            out.append(e)
    return {"repo": map_repo_name(root), "root": root, "sha": sha, "built_at": time.time(), "entries": out}


def _map_batches(want):
    """want in batches of at most MAP_BATCH_FILES files and about MAP_BATCH_BYTES bytes."""
    batch, n = [], 0
    for w in want:
        if batch and (n + w[2] > MAP_BATCH_BYTES or len(batch) >= MAP_BATCH_FILES):
            yield batch
            batch, n = [], 0
        batch.append(w)
        n += w[2]
    if batch:
        yield batch


def map_key(e):
    return f"{e[0]}|{e[2]}|{e[3]}"


def map_row(e):
    return {"key": map_key(e), "path": e[0], "line": e[1], "kind": e[2], "name": e[3], "purpose": e[4]}


def _map_entry_of(cells):
    """An entry from a tab row (data another agent wrote: checked and cut), or None."""
    if not isinstance(cells, dict) or cells.get("kind") not in MAP_KINDS:
        return None
    path, name = cells.get("path"), cells.get("name")
    if not isinstance(path, str) or not isinstance(name, str) or not path or map_skip(path):
        return None
    try:
        line = max(0, int(float(cells.get("line") or 0)))
    except (TypeError, ValueError):
        line = 0
    p = cells.get("purpose")
    return [_clean(path, 500), line, cells["kind"], _clean(name, 200), _clean(p, 200) if isinstance(p, str) else ""]


def _map_same(old, row):
    if not isinstance(old, dict):
        return False
    e = _map_entry_of(old)
    return e is not None and map_row(e) == row


def map_tab_name(repo):
    return f"Project map: {repo}"


def map_local_path(root):
    tag = hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:20]
    return os.path.join(STATE, f"projectmap-{tag}.json")
