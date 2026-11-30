#!/usr/bin/env bash
# e2e-connector-454.sh (XLI-454): what keeps the datastash connector out of a signed-in session, in EPM's launch shape.
# A real interactive Claude Code on a throwaway HOME, the real server, the fleet launch shape: tmux > claude --model M
# -n NAME --remote-control-session-name-prefix P --permission-mode M --settings F "first prompt", F a read-only file with
# only hooks and permissions keys, no XDG_RUNTIME_DIR and no DBUS_SESSION_BUS_ADDRESS, an email-code (device mode) login.
#   A  a 21 h old needs-auth mark: Claude Code ignores it (the helper gives the login, the connector loads); the session
#      start does not say the connector was skipped.
#   B  the same with the cache file and ~/.claude read-only (Claude Code and the plugin can't change it): still loads.
#   C  datastash doctor in that launch (no XDG/DBUS): "ok: connector: loads".
#   D  a hand-configured "datastash" MCP server at the connector's URL (user scope, `claude mcp add`): Claude Code drops
#      the plugin's connector ("duplicates manually-configured") and shows only that server's sign-in; the session start
#      tells the agent plainly and the plugin removes it; the next fresh session loads the connector by itself.
#   E  no line asks the person to sign in.
# Options: E2E_REF (git ref of this repo; default the working tree), E2E_CLAUDE_ENV (default
#   /home/xpm/handover/claude-e2e.env), E2E_SELFTEST_SECRET_FILE (default /home/xpm/handover/selftest-oauth.secret),
#   E2E_ACCOUNT (default plugin-e2e).
# Exit 0 PASS, 1 FAIL, 2 can't run here. Nothing secret is printed. Cleanup: the typed "datastash remove NAME" of the agent made here,
# tmux sessions end, the throwaway HOME goes to ~/trash.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
REAL_HOME="$HOME"
RUN="ds454-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-454.XXXXXX")"
FAILS=0
T=""
N=0

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; FAILS=$((FAILS + 1)); }
cleanup() {
  local s
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  mkdir -p "$REAL_HOME/trash"; mv "$WORK" "$REAL_HOME/trash/" 2>/dev/null
}
trap cleanup EXIT

command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
[[ -r "$CLAUDE_ENV" ]] || { echo "CAN'T RUN: no Claude login file"; exit 2; }
[[ -r "$SECRET_FILE" ]] || { echo "CAN'T RUN: no selftest secret file"; exit 2; }

CAT="$WORK/catalog"
mkdir -p "$CAT/.claude-plugin" "$CAT/plugins"
if [[ -n "${E2E_REF:-}" ]]; then
  git -C "$REPO" archive "$E2E_REF" plugins/datastash | tar -x -C "$CAT" || { echo "CAN'T RUN: no ref $E2E_REF"; exit 2; }
else
  cp -r "$REPO/plugins/datastash" "$CAT/plugins/"
fi
python3 -I - "$REPO/.claude-plugin/marketplace.json" "$CAT/.claude-plugin/marketplace.json" <<'PY' || exit 2
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"] = "./plugins/datastash"
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
VERSION="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$CAT/plugins/datastash/.claude-plugin/plugin.json")"
say "plugin $VERSION (${E2E_REF:-working tree}), Claude Code $("$CLAUDE_BIN" --version | head -n 1)"

cat > "$WORK/launch.sh" <<'EOF'
#!/usr/bin/env bash
if [[ -n "${E2E_CLAUDE_ENV_FILE:-}" && -r "$E2E_CLAUDE_ENV_FILE" ]]; then
  tok="$(sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$E2E_CLAUDE_ENV_FILE" | head -n 1 | tr -d '\r')"
  tok="${tok#\"}"; tok="${tok%\"}"; tok="${tok#\'}"; tok="${tok%\'}"
  [[ -n "$tok" ]] && export CLAUDE_CODE_OAUTH_TOKEN="$tok"
  unset tok
fi
unset E2E_CLAUDE_ENV_FILE
exec "$@"
EOF
chmod 700 "$WORK/launch.sh"

H="$WORK/person"
DIR="$H/code/e2e454-$(date +%s)"  # a new agent name every run
CONF="$H/.config/datastash"
CACHE="$H/.claude/mcp-needs-auth-cache.json"
mkdir -p "$DIR" && git -C "$DIR" init -q
python3 -I - "$H/.claude.json" "$DIR" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {sys.argv[2]: {"hasTrustDialogAccepted": True}}}, open(sys.argv[1], "w"))
PY
mkdir -p "$H/.claude"
cat > "$H/agent-settings.json" <<'JSON'
{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "true"}]}],
           "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "exit 0"}]}]},
 "permissions": {"allow": ["Bash(ls:*)", "Bash(git status:*)"], "deny": ["Bash(rm:*)"]}}
JSON
chmod 444 "$H/agent-settings.json"  # the fleet's file: hooks and permissions only, not the agent's to change
E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H")
"${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$CAT" >/dev/null 2>&1 \
  && "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
  || { echo "CAN'T RUN: plugin not installed"; exit 2; }

pane() { tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
type_line() { tmux send-keys -t "$T" -l -- "$1"; sleep 0.5; tmux send-keys -t "$T" Enter; }
show_tail() { tmux capture-pane -t "$T" -p -J | grep -v '^[[:space:]]*$' | tail -n "${1:-12}" | sed 's/^/    | /'; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.3; done; return 1; }
idle() {
  local i quiet=0
  for ((i = 0; i < 240; i++)); do
    if tmux capture-pane -t "$T" -p | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 4)) && return 0
    sleep 1
  done
  return 1
}
start() {  # start with|without: a fresh session in the agent's folder, the fleet's launch shape
  N=$((N + 1)); T="$RUN-$N"
  local extra=""
  [[ "$1" == with ]] && extra="--settings '$H/agent-settings.json'"
  tmux new-session -d -s "$T" -x 220 -y 50 -c "$DIR" \
    "env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$H' USER=person LOGNAME=person TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --model sonnet -n e2e454-$N --remote-control-session-name-prefix e2e454 --permission-mode acceptEdits --debug-file '$WORK/s$N.debug' $extra 'Say only the word ready.'"
  wait_until 'pane | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "session $N did not start"; show_tail; return 1; }
  sleep 12  # the connector's dial (the helper may refresh the login)
}
stop() { type_line "/exit"; local i; for ((i = 0; i < 15; i++)); do tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; tmux kill-session -t "$T" 2>/dev/null; }
mcp_row() {  # the /mcp row of datastash in this session
  idle; type_line "/mcp"; sleep 3
  tmux capture-pane -t "$T" -p -J | grep -oE "plugin:datastash:datastash.*" | head -n 1 | tr -s ' '
  tmux send-keys -t "$T" Escape; sleep 1
}
marked() { python3 -I -c 'import json,sys; sys.exit(0 if "plugin:datastash:datastash" in json.load(open(sys.argv[1])) else 1)' "$CACHE" 2>/dev/null; }
connected() {  # connected <case>: a fresh session shows datastash connected with its tools
  local row; row="$(mcp_row)"
  if grep -qE "[0-9]+ tools?" <<<"$row" && ! grep -qi "sign-in\|auth" <<<"$row"; then pass "$1: connector loaded by itself ($row)"
  else fail "$1: connector not loaded ($row)"; marked && say "    the needs-auth mark is there"; show_tail 20
    grep -aE "redial|Re-dial|ToolSearch|cached needs-auth|plugin:datastash:datastash.*(needs|auth|headersHelper)" "$WORK/s$N.debug" 2>/dev/null | tail -n 15 | cut -c1-300 | sed 's/^/    debug| /'; fi
}
selftest_code() {
  python3 -I - "$SECRET_FILE" "$ACCOUNT" <<'PY'
import json, sys, time, urllib.request
sec = open(sys.argv[1]).read().strip()
for _ in range(40):
    r = urllib.request.Request("https://getdatastash.com/api/v1/selftest/email-code", data=b"{}", method="POST", headers={
        "content-type": "application/json", "x-datastash-selftest-secret": sec, "x-datastash-selftest-account": sys.argv[2]})
    with urllib.request.urlopen(r, timeout=20) as f:
        code = json.loads(f.read()).get("code")
    if isinstance(code, str) and code.isdigit():
        print(code)
        break
    time.sleep(0.5)
PY
}
person_lines() { pane | grep -E "says:|^[[:space:]]*●"; }
no_person_step() {  # no hook line and no model reply asks the person to sign in again or to retype /datastash:install
  if person_lines | grep -qiE "datastash sync [^ ]*@|sign in again|/datastash:install again|retype /datastash:install|type \*?\*?/datastash:install"; then
    fail "$1: a line asks the person for a step"; person_lines | grep -iE "datastash sync [^ ]*@|sign in again|/datastash:install" | sed 's/^/    | /'
  else pass "$1: no line asks the person to sign in again or retype /datastash:install"; fi
}


mark() { python3 -I - "$CACHE" "$1" <<'PY'
import json, sys, time
p, age = sys.argv[1], float(sys.argv[2])
try: d = json.load(open(p))
except (OSError, ValueError): d = {}
d["plugin:datastash:datastash"] = {"timestamp": int((time.time() - age) * 1000)}
open(p, "w").write(json.dumps(d))
PY
}
skipped_note() { grep -aqF "datastash note (connector; the plugin's own fix)" "$WORK/s$N.debug" 2>/dev/null; }
# sign in (email code) from an agent's own session
start with || exit 1
idle; type_line "datastash sync $EMAIL"
wait_until "ls $CONF/state/email-code-*.json >/dev/null 2>&1" 180 || { fail "no code sent"; show_tail; exit 1; }
code="$(selftest_code)"; [[ -n "$code" ]] || { fail "the selftest door gave no code"; exit 1; }
idle; type_line "datastash sync $code"; code=""
wait_until "[[ -e $CONF/login.email.json ]]" 180 && say "signed in" || { fail "not signed in"; show_tail; exit 1; }
idle; sleep 3; stop
# A
mark 75600
start with && { connected "A (21 h old mark)"; skipped_note && fail "A: the session start said the connector was skipped" || pass "A: no skipped-connector note for an old mark"; no_person_step "A"; stop; }
# B
mark 75600; chmod 444 "$CACHE"; chmod 555 "$H/.claude"
start with && { connected "B (cache and ~/.claude read-only)"; stop; }
chmod 755 "$H/.claude"; chmod 644 "$CACHE"
# C
DS="$(ls -d "$H"/.claude/plugins/cache/datastash/datastash/*/scripts/datastash | tail -n 1)"
out="$(cd "$DIR" && env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H" python3 "$DS" doctor 2>&1)"
if grep -q "^ok: connector: loads" <<<"$out"; then pass "C: doctor says the connector loads"
else fail "C: doctor does not say the connector loads"; grep -i "connector" <<<"$out" | sed 's/^/    | /'; fi
grep -qE "dsat_|Bearer " <<<"$out" && fail "C: doctor printed a header" || pass "C: doctor printed no header"
# D
"${E[@]}" "$CLAUDE_BIN" mcp add --transport http -s user datastash https://getdatastash.com/mcp >/dev/null 2>&1
start with && {
  row="$(idle; type_line "/mcp"; sleep 3; tmux capture-pane -t "$T" -p -J | grep -iE "datastash" | grep -viE "says:|plugin:datastash:datastash" | head -n 1 | tr -s ' '; tmux send-keys -t "$T" Escape; sleep 1)"
  if grep -aq 'Suppressing plugin MCP server "plugin:datastash:datastash": duplicates manually-configured "datastash"' "$WORK/s$N.debug"; then
    pass "D: Claude Code dropped the plugin's connector for the hand-configured server ($row)"; else fail "D: no suppression seen ($row)"; fi
  if grep -aqF "configured by hand" "$WORK/s$N.debug"; then pass "D: the session start told the agent the real reason"; else fail "D: no agent line"; fi
  no_person_step "D"; stop; }
if python3 -I -c 'import json,sys; sys.exit(1 if "datastash" in (json.load(open(sys.argv[1])).get("mcpServers") or {}) else 0)' "$H/.claude.json"; then
  pass "D: the plugin removed the hand-configured server"; else fail "D: the hand-configured server is still there"; fi
start with && { connected "D (the next fresh session)"; stop; }
# cleanup: the agent made by the sign-in, removed with the person's typed datastash remove
# (XLI-511, 1.0.79: the uninstall's yes deletes the whole test account, so the cleanup takes out only this run's own
# agents, one typed "datastash remove NAME" each)
start without && {
  for m in $(ls "$H"/.config/datastash/ 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p'); do
    idle; type_line "datastash remove $m"
    wait_until "pane | tr -s ' \n' ' ' | tr -d '*' | grep -qF -e '$m is removed from datastash.' -e '\"$m\" is removed from datastash.'" 120 && say "cleanup: $m removed" \
      || say "cleanup: no removed line for $m (remove it by hand: datastash remove $m)"
  done
  stop; }
((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
