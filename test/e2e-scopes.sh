#!/usr/bin/env bash
# e2e-scopes.sh (XLI-475): datastash installed in TWO scopes at different versions, with the real Claude Code, on a
# throwaway HOME (the real case: user scope at an older release, project scope for the home folder at a newer one).
#   1. user scope at E2E_OLD (default v1.0.54), then project scope (the home folder) at E2E_MID (v1.0.55): a local
#      catalog, the repo's own pinned to each tag's commit (the plugin itself comes from GitHub at that tag).
#   2. A real interactive session in the home folder loads the USER copy (the first entry of installed_plugins.json),
#      not the newer project copy; doctor's "a new session here loads" says the same.
#   3. The catalog is pinned to E2E_NEW (v1.0.56). This branch's self_update() runs as the old user copy would
#      (CLAUDE_PLUGIN_ROOT = that copy, the release list from this repo's own tags): it refreshes the catalog with
#      Claude Code, checks the pin and runs `claude plugin update --scope` for EVERY scope: both entries reach E2E_NEW.
#   4. A fresh real session in the home folder loads E2E_NEW; doctor shows no version problem.
# Exit 0 PASS, 1 FAIL, 2 can't run here (no tmux, claude or GitHub). The throwaway HOME goes to ~/trash at the end.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
OLD="${E2E_OLD:-v1.0.54}"; MID="${E2E_MID:-v1.0.55}"; NEW="${E2E_NEW:-v1.0.56}"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-scopes.XXXXXX")"
H="$WORK/home/sam"; CAT="$WORK/catalog"; RUN="dsscopes-$$"; FAILS=0
say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; FAILS=$((FAILS + 1)); }
cleanup() {
  tmux kill-session -t "$RUN" 2>/dev/null
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  mkdir -p "$REAL_HOME/trash"; mv "$WORK" "$REAL_HOME/trash/" 2>/dev/null
}
trap cleanup EXIT
command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
git ls-remote --tags https://github.com/xlsx-for-ai-dev/datastash-claude-code.git "$OLD" >/dev/null 2>&1 \
  || { echo "CAN'T RUN: GitHub does not answer"; exit 2; }
for t in "$OLD" "$MID" "$NEW"; do git -C "$REPO" rev-parse --verify --quiet "$t^{commit}" >/dev/null \
  || { echo "CAN'T RUN: no tag $t here (git fetch --tags)"; exit 2; }; done

mkdir -p "$H" "$CAT/.claude-plugin"
printf '{"hasCompletedOnboarding": true, "theme": "dark"}\n' > "$H/.claude.json"
pin() {
  python3 -I - "$REPO/.claude-plugin/marketplace.json" "$CAT/.claude-plugin/marketplace.json" "$1" \
    "$(git -C "$REPO" rev-parse "$1^{commit}")" <<'PY'
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"].update(ref=sys.argv[3], sha=sys.argv[4])
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
}
ENVV=(env -i "PATH=$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" "HOME=$H" USER=sam LOGNAME=sam TERM=xterm-256color
      LANG=C.UTF-8 DATASTASH_NO_NETWORK=1)
cc() { (cd "$H" && "${ENVV[@]}" "$CLAUDE_BIN" "$@" >/dev/null 2>&1); }
entries() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(" ".join(e["scope"]+"="+e["version"] for e in d["plugins"]["datastash@datastash"]))' "$H/.claude/plugins/installed_plugins.json" 2>/dev/null; }
loaded() {  # loaded: start a real interactive session in the home folder; the version its hooks ran
  local f="$H/.config/datastash/state/version-seen.json" i
  mv "$f" "$WORK/seen-$RANDOM" 2>/dev/null
  tmux new-session -d -s "$RUN" -x 200 -y 50 -c "$H" "$(printf '%q ' "${ENVV[@]}" "$CLAUDE_BIN")"
  for ((i = 0; i < 40; i++)); do
    tmux capture-pane -t "$RUN" -p | grep -q "trust this folder" && { tmux send-keys -t "$RUN" Down; sleep .5; tmux send-keys -t "$RUN" Enter; }
    [[ -s "$f" ]] && break; sleep 1
  done
  sleep 2; tmux kill-session -t "$RUN" 2>/dev/null; sleep 1
  python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$f" 2>/dev/null || echo none
}
doctor_versions() {  # this branch's doctor in the home folder: its version lines
  (cd "$H" && "${ENVV[@]}" python3 "$REPO/plugins/datastash/scripts/datastash" doctor 2>&1 | grep -E "^[a-z]+: version" | sed "s#$H#~#g")
}

pin "$OLD"; cc plugin marketplace add "$CAT"; cc plugin install datastash@datastash --scope user
pin "$MID"; cc plugin marketplace update datastash; cc plugin install datastash@datastash --scope project
got="$(entries)"
[[ "$got" == "user=${OLD#v} project=${MID#v}" ]] && pass "1: two scopes installed ($got)" || { fail "1: installs ($got)"; exit 1; }

v="$(loaded)"
[[ "$v" == "${OLD#v}" ]] && pass "2: a session in the home folder loads the user copy $v, not the newer project copy" \
  || fail "2: the session loaded $v (want ${OLD#v})"
d="$(doctor_versions)"; echo "$d" | sed 's/^/    | /'
grep -q "a new session here loads ${OLD#v};" <<<"$d" && pass "2: doctor says a new session here loads ${OLD#v}" \
  || fail "2: doctor's next-session version"
grep -q "Start a new session to use" <<<"$d" && fail "2: doctor says to start a new session (a new one loads the old copy)" \
  || pass "2: doctor does not say \"start a new session\""

pin "$NEW"
res="$(cd "$H" && "${ENVV[@]}" CLAUDE_PLUGIN_ROOT="$H/.claude/plugins/cache/datastash/datastash/${OLD#v}" \
  python3 -I - "$REPO" "${OLD#v}" "${NEW#v}" <<'PY'
import importlib.machinery, importlib.util, json, sys
repo, old = sys.argv[1], sys.argv[2]
src = repo + "/plugins/datastash/scripts/datastash"
loader = importlib.machinery.SourceFileLoader("ds475", src)
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("ds475", loader))
loader.exec_module(ds)
ds.PLUGIN_VERSION = old                     # as the old user copy runs it
real = ds._ls_remote
new = ds.version_tuple(sys.argv[3])
def tags(repo_=None):  # the release list: this repo's own tags up to E2E_NEW (a local path, no network)
    out = real(repo) or ""
    return "".join(l + "\n" for l in out.splitlines()
                   if not ds.version_tuple(l.rsplit("/v", 1)[-1].replace("^{}", "")) or
                   ds.version_tuple(l.rsplit("/v", 1)[-1].replace("^{}", "")) <= new)
ds._ls_remote = tags
r = ds.self_update(now=1000)
print(r, json.dumps(ds.read_json(ds.SELF_UPDATE_FILE, {}).get("scopes")))
PY
)"
say "self_update: $res"
got="$(entries)"
[[ "${res%% *}" == updated && "$got" == "user=${NEW#v} project=${NEW#v}" ]] \
  && pass "3: self-update brought every scope to ${NEW#v} ($got)" || fail "3: after self-update: $res / $got"

v="$(loaded)"
[[ "$v" == "${NEW#v}" ]] && pass "4: a fresh session in the home folder loads $v" || fail "4: the fresh session loaded $v"
d="$(doctor_versions)"; echo "$d" | sed 's/^/    | /'
grep -q "^problem: version" <<<"$d" && fail "4: doctor still names a version problem" || pass "4: doctor names no version problem"

if ((FAILS)); then say "FAIL ($FAILS)"; exit 1; fi
say "PASS"
