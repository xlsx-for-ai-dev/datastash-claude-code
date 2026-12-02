#!/usr/bin/env bash
# e2e-subfolder-agent.sh (XLI-515): the 12-01 case, typed into a real interactive Claude Code on a throwaway HOME. An
# agent login (a server login, no desktop) whose agent is the home folder's; a session in a folder under it (~/x) signs
# in by emailed code. Before 1.0.86 the session start and the sign-in registered a NEW agent named after the folder
# ("x"), got its key and linked ~/x to it, and the Stop hook told the session "this folder has no datastash agent ...
# Type /datastash:install". Steps:
#   1. a session in the home folder: datastash sync EMAIL, datastash sync CODE: the home folder's agent (named as the
#      login, a new name every run) is set up with its key on this computer.
#   2. a NEW session in ~/x (a plain folder, no link of its own): its session start, then datastash sync EMAIL again
#      (the incident), then one ordinary turn (its end runs the Stop hook). XLI-530 (1.0.94) item 1: the sign-in typed
#      again with the same email changes nothing: no code, and the one line "Already signed in as <agent> on <computer>.
#      Nothing changed; nothing more to do."
# PASS when, after step 2: the computer holds exactly one agent (the home folder's; no "x" or any other), doctor run in
# ~/x says the folder is that agent, and no hook line said "this folder has no datastash agent" or 0.9.x. The code is
# read through datastash's selftest door for the selftest test account (as test/e2e-email-timing.sh; never printed).
# The throwaway HOME's datastash folder is set with DATASTASH_CONFIG_DIR (inside that HOME).
# Options: E2E_REF (git ref of this repo to install; default: the working tree; E2E_REF=v1.0.85 shows the old FAIL),
#   E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env), E2E_SELFTEST_SECRET_FILE (default
#   /home/xpm/handover/selftest-oauth.secret), E2E_ACCOUNT (default plugin-e2e).
# Exit 0 PASS, 1 FAIL, 2 can't run here. Cleanup: every agent this run made is removed with the typed "datastash remove
# NAME" (the test account back at rest), tmux sessions end, the throwaway HOME goes to ~/trash.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
REAL_HOME="$HOME"
RUN="dssub-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-sub.XXXXXX")"
LOGIN="e2e515$(date +%s)"  # the agent login's OS user name, so its home folder's agent is a new name every run
FAILS=0
T=""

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

H="$WORK/home/$LOGIN"; SUB="$H/x"
DS="$H/dsconf"  # this throwaway HOME's datastash folder (DATASTASH_CONFIG_DIR)
CLEAN_PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin"
mkdir -p "$SUB" "$H/.claude"
python3 -I - "$H/.claude.json" "$H" "$SUB" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {p: {"hasTrustDialogAccepted": True} for p in sys.argv[2:]}}, open(sys.argv[1], "w"))
PY
henv() { env -i PATH="$CLEAN_PATH" HOME="$H" USER="$LOGIN" LOGNAME="$LOGIN" DATASTASH_CONFIG_DIR="$DS" "$@"; }
henv "$CLAUDE_BIN" plugin marketplace add "$CAT" >/dev/null 2>&1 \
  && henv "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
  || { echo "CAN'T RUN: plugin not installed"; exit 2; }

pane() { tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }
count() { flat | grep -oF -- "$1" | wc -l; }
type_line() { tmux send-keys -t "$T" -l -- "$1"; sleep 0.5; tmux send-keys -t "$T" Enter; }
show_tail() { tmux capture-pane -t "$T" -p -J | grep -v '^[[:space:]]*$' | tail -n "${1:-12}" | sed 's/^/    | /'; }
wait_until() {  # wait_until <shell condition> <seconds>
  local end
  end=$(( $(date +%s) + $2 ))
  while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.2; done
  return 1
}
idle() {  # the session's turns are over: no "esc to interrupt" for 5 s running
  local i quiet=0
  for ((i = 0; i < 240; i++)); do
    if tmux capture-pane -t "$T" -p | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 5)) && return 0
    sleep 1
  done
  return 1
}
selftest_code() {  # the test account's kept code, once (never printed: it goes straight into the typed line)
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
start() {  # start <name> <folder>
  T="$RUN-$1"
  tmux new-session -d -s "$T" -x 220 -y 50 -c "$2" \
    "env -i PATH='$CLEAN_PATH' HOME='$H' USER='$LOGIN' LOGNAME='$LOGIN' DATASTASH_CONFIG_DIR='$DS' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default"
  wait_until 'pane | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "$1: claude did not start"; show_tail; return 1; }
  sleep 6
}
COMPUTER=""  # this computer's name, from step 1's success block
sign_in() {  # sign_in <label>: the person's two typed lines; 0 when the plugin showed "Signed in. Nothing more to do."
  local code done0
  type_line "datastash sync $EMAIL"
  wait_until 'flat | grep -qE "says: (datastash: )?Check your email for a 6-digit code\. Then type just the code here\."' 180 || { fail "$1: no Check your email line"; show_tail; return 1; }
  code="$(selftest_code)"
  [[ -n "$code" ]] || { fail "$1: the selftest door gave no code"; return 1; }
  done0="$(count "says: datastash: Signed in. Nothing more to do.")"
  type_line "datastash sync $code"; code=""
  wait_until '[[ "$(count "says: datastash: Signed in. Nothing more to do.")" -gt '"$done0"' ]]' 180 || { fail "$1: \"Signed in. Nothing more to do.\" not shown"; show_tail; return 1; }
  COMPUTER="$(flat | grep -oE "Signed in\. Nothing more to do\. Computer: [^ ]+" | tail -n 1 | sed 's/.*Computer: //')"
  return 0
}
sign_in_again() {  # sign_in_again <label>: XLI-530 item 1: the same email typed again on this signed-in computer
  local line="says: datastash: Already signed in as $LOGIN on $COMPUTER. Nothing changed; nothing more to do." n0
  n0="$(count "$line")"
  type_line "datastash sync $EMAIL"
  if wait_until '[[ "$(count "'"$line"'")" -gt '"$n0"' ]]' 180; then pass "$1: shown \"Already signed in as $LOGIN on $COMPUTER. Nothing changed; nothing more to do.\""
  else fail "$1: the Already signed in line is not shown"; show_tail; return 1; fi
  flat | grep -qF "Check your email for a 6-digit code" && { fail "$1: a code was asked for"; return 1; }
  pass "$1: no code asked for"
  return 0
}
agents_here() { ls "$DS" 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p' | sort | tr '\n' ' ' | sed 's/ $//'; }
remove_all() {  # the test account back at rest: every agent this run made, one typed "datastash remove NAME" each
  [[ -e "$DS/login.email.json" ]] || return 0
  local m
  for m in $(agents_here); do
    idle
    type_line "datastash remove $m"
    if wait_until "flat | grep -qF -e '$m is removed from datastash.' -e '\"$m\" is removed from datastash.'" 120; then say "cleanup: $m removed"
    else say "cleanup: no removed line for $m (remove it by hand on the test account: datastash remove $m)"; fi
  done
}

# 1. the home folder's agent, on this agent login
start home "$H" || exit 1
say "== 1: sign-in in the home folder (agent login $LOGIN)"
if sign_in "home"; then
  wait_until '[[ -n "$(agents_here)" ]]' 30
  [[ -n "$COMPUTER" ]] || fail "1: the success block names no computer"
  if [[ "$(agents_here)" == "$LOGIN" ]]; then pass "1: the home folder's agent \"$LOGIN\" is set up with its key here"
  else fail "1: agents here after the home sign-in: '$(agents_here)' (want '$LOGIN')"; remove_all; exit 1; fi
else remove_all; exit 1; fi
idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null

# 2. the incident: a new session in ~/x, its session start, the emailed-code sign-in, one ordinary turn
start sub "$SUB" || { start home2 "$H" && remove_all; exit 1; }
say "== 2: a session in ~/x types the sign-in again"
sleep 10  # the session start's background setup (1.0.85: registered "x" here by itself)
sign_in_again "x" || true
sleep 8
idle
type_line "Reply with just the word ok."
wait_until 'flat | grep -qiE "(^| )ok( |$)"' 120 || say "note: no model reply seen (the Stop hook runs at the turn's end either way)"
idle; sleep 12  # the Stop hook's listener restart
got="$(agents_here)"
if [[ "$got" == "$LOGIN" ]]; then pass "2: no new agent: the computer holds only \"$LOGIN\""
else fail "2: agents here after the ~/x sign-in: '$got' (want only '$LOGIN'; 1.0.85 made 'x')"; fi
if flat | grep -qiE "this folder has no datastash agent|0\.9\.x|older login"; then
  fail "2: a hook line said this folder has no agent (or 0.9.x)"; pane | grep -iE "no datastash agent|0\.9" | sed 's/^/    | /'
else pass "2: no \"no agent\" or 0.9.x line"; fi
doc="$(cd "$SUB" && timeout 120 env -i PATH="$CLEAN_PATH" HOME="$H" USER="$LOGIN" LOGNAME="$LOGIN" DATASTASH_CONFIG_DIR="$DS" \
  CLAUDE_PROJECT_DIR="$SUB" python3 "$CAT/plugins/datastash/scripts/datastash" doctor 2>&1 | grep -F "agent: " | head -n 1)"
if grep -qF "this folder is \"$LOGIN\"" <<<"$doc"; then pass "2: doctor in ~/x: $doc"
else fail "2: doctor in ~/x: ${doc:-no agent line}"; fi

remove_all
tmux kill-session -t "$T" 2>/dev/null
((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
