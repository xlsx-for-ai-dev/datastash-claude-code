#!/usr/bin/env bash
# e2e-connector-signedin.sh (XLI-448): on a signed-in computer, a fresh session's datastash connector loads by itself.
# A real interactive Claude Code on a throwaway HOME, the real server (https://getdatastash.com), the agent launch shape
# the fleet uses: tmux > claude --model M -n NAME --remote-control-session-name-prefix P --permission-mode M --settings F.
#   1  a session that starts before this computer is signed in: /mcp shows datastash "needs sign-in" and Claude Code
#      writes its needs-auth mark (<config dir>/mcp-needs-auth-cache.json).
#   2  in that same session (an agent's shell) the person types `datastash sync EMAIL`, then `datastash sync CODE` (the
#      code read through datastash's selftest door, never printed): the computer is signed in and the mark is gone.
#   3  a fresh session with the launch shape and --settings, then one without --settings: /mcp shows datastash
#      connected with its tools, never "needs sign-in".
#   4  the same after the login's 15-minute access token has run out (its expiry moved into the past here): the
#      connector's helper refreshes it itself and the fresh session connects.
#   5  a needs-auth mark that is fresh when a session starts on a signed-in computer (a helper that got no token in
#      time): Claude Code skips the connector for that whole session before any hook runs. 5a: the session start removes
#      the mark and tells the agent plainly (the datastash command now, a fresh session for the tools); the next fresh
#      session connects by itself. 5b: `datastash doctor` names the mark as a problem and removes it (that one entry only); a fresh session
#      connects.
#   6  no hook line and no model reply tells the person to sign in again or to retype /datastash:install.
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
RUN="ds448-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-448.XXXXXX")"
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
DIR="$H/code/e2e448-$(date +%s)"  # a new agent name every run
CONF="$H/.config/datastash"
CACHE="$H/.claude/mcp-needs-auth-cache.json"
mkdir -p "$DIR" && git -C "$DIR" init -q
python3 -I - "$H/.claude.json" "$DIR" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {sys.argv[2]: {"hasTrustDialogAccepted": True}}}, open(sys.argv[1], "w"))
PY
mkdir -p "$H/.claude"
printf '{"permissions": {"allow": ["Bash(ls:*)"]}}\n' > "$H/agent-settings.json"  # the agent's own settings file
chmod 600 "$H/agent-settings.json"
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
    "env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$H' USER=person LOGNAME=person TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --model sonnet -n e2e448-$N --remote-control-session-name-prefix e2e448 --permission-mode acceptEdits --debug-file '$WORK/s$N.debug' $extra"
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

# 1 before the sign-in
start with || exit 1
row="$(mcp_row)"
if grep -qi "sign-in\|auth" <<<"$row" && marked; then pass "1: not signed in: datastash needs sign-in and the mark is written ($row)"
else fail "1: expected needs sign-in and a mark ($row)"; fi
# 2 the sign-in typed in this agent's own session
type_line "datastash sync $EMAIL"
wait_until "ls $CONF/state/email-code-*.json >/dev/null 2>&1" 180 || { fail "2: no code sent"; show_tail; exit 1; }
code="$(selftest_code)"; [[ -n "$code" ]] || { fail "2: the selftest door gave no code"; exit 1; }
idle; type_line "datastash sync $code"; code=""
if wait_until "[[ -e $CONF/login.email.json ]]" 180; then pass "2: signed in from the agent's session"; else fail "2: not signed in"; show_tail; exit 1; fi
idle; sleep 3
if marked; then fail "2: the needs-auth mark is still there after the sign-in"; else pass "2: the mark is gone after the sign-in"; fi
no_person_step "2"
stop
# 3 fresh sessions, with and without --settings
start with && { connected "3 (--settings)"; no_person_step "3 (--settings)"; stop; }
start without && { connected "3 (no --settings)"; stop; }
# 4 after the 15-minute access token ran out
python3 -I - "$CONF/login.access.json" <<'PY'
import json, os, sys
p = sys.argv[1]; d = json.load(open(p)); d["exp"] = 1  # as if the 15 minutes were over (the token itself is untouched)
fd = os.open(p + ".t", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); os.write(fd, json.dumps(d).encode()); os.close(fd)
os.replace(p + ".t", p)
PY
start with && { connected "4 (access token ran out)"; stop; }
# 5 a stale mark on a signed-in computer, fresh when a session starts (Claude Code reads it before any hook runs)
mark() { python3 -I - "$CACHE" <<'PY'
import json, sys, time
p = sys.argv[1]
try: d = json.load(open(p))
except (OSError, ValueError): d = {}
d["plugin:datastash:datastash"] = {"timestamp": int(time.time() * 1000)}
open(p, "w").write(json.dumps(d))
PY
}
mark
start with && {
  row="$(mcp_row)"; say "5a: the session that started with the mark (Claude Code read it before any hook): $row"
  if grep -qF "datastash note (connector; the plugin's own fix)" "$WORK/s$N.debug" 2>/dev/null && ! marked; then
    pass "5a: the session start removed the mark and told the agent (datastash command now, a fresh session for the tools)"
  else fail "5a: no connector note at the session start, or the mark is still there"; fi
  type_line "Say only the word ready."; sleep 5; idle; no_person_step "5a"; stop; }
start with && { connected "5a (the next fresh session, no doctor, nothing typed)"; stop; }
mark
DS="$(ls -d "$H"/.claude/plugins/cache/datastash/datastash/*/scripts/datastash | tail -n 1)"
out="$(cd "$DIR" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$H" python3 "$DS" doctor 2>&1)"
if grep -q "connector marked needs sign-in while this computer is signed in" <<<"$out"; then pass "5b: doctor names the stale mark"
else fail "5b: doctor did not name the stale mark"; grep -iE "connector|mark" <<<"$out" | sed 's/^/    | /'; fi
if marked; then fail "5b: doctor left the mark"; else pass "5b: doctor removed the mark"; fi
start with && { connected "5b (after doctor)"; stop; }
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
