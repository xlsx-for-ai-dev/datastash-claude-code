#!/usr/bin/env bash
# XLI-556 (1.0.97): the computer signs in once (step 1, in the home folder); then a new home session, a non-git
# subfolder (~/x), a git repo's subfolder and its worktree each work with 0 typed lines: the home folder and ~/x are
# their own agents, the repo's subfolder and worktree are the repo's ("work"); no agent key, proof or link file is
# written; cleanup is the typed "dds logout". The steps below are what it replaced.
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

H="$WORK/home/$LOGIN"; SUB="$H/x"; REPO="$H/work"; WT="$H/work-wt"
DS="$H/dsconf"  # this throwaway HOME's datastash folder (DATASTASH_CONFIG_DIR)
CLEAN_PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin"
mkdir -p "$SUB" "$H/.claude" "$REPO/src"
# XLI-556: a git repo with a worktree: the worktree and the repo's subfolders are the repo's agent
git -C "$REPO" init -q && git -C "$REPO" -c user.email=e2e@example.invalid -c user.name=e2e commit -q --allow-empty -m init \
  && git -C "$REPO" worktree add -q "$WT" 2>/dev/null || { echo "CAN'T RUN: no git worktree"; exit 2; }
python3 -I - "$H/.claude.json" "$H" "$SUB" "$REPO/src" "$WT" <<'PY'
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
agents_here() {  # XLI-556: the folder agents this computer has worked with (names from their local records)
  python3 -I - "$DS" <<'PY'
import glob, json, os, sys
names = []
for p in glob.glob(os.path.join(sys.argv[1], "agent-*.json")):
    try:
        c = json.load(open(p))
    except (OSError, ValueError):
        continue
    if c.get("folder_agent") and c.get("name"):
        names.append(c["name"])
print(" ".join(sorted(names)))
PY
}
no_old_files() {  # XLI-556: no agent key, session proof or folder link file is ever written
  find "$DS" -type f \( -name '*.key' -o -name '*.proof' -o -name '*link*' -o -name 'session-agent-*' \) 2>/dev/null | wc -l
}
remove_all() {  # the test account back at rest: this computer signs out (its folder agents stop with it)
  [[ -e "$DS/login.email.json" ]] || return 0
  idle
  type_line "dds logout"
  wait_until '[[ ! -e "$DS/login.json" ]]' 120 && say "cleanup: signed out" || say "cleanup: no sign-out seen (sign the test computer out by hand)"
}
doctor_in() {  # doctor_in <folder>: doctor's agent line for a session there
  (cd "$1" && timeout 120 env -i PATH="$CLEAN_PATH" HOME="$H" USER="$LOGIN" LOGNAME="$LOGIN" DATASTASH_CONFIG_DIR="$DS" \
    CLAUDE_PROJECT_DIR="$1" python3 "$CAT/plugins/datastash/scripts/datastash" doctor 2>&1 | grep -F "agent: " | head -n 1)
}
plain_turn() {  # one ordinary turn, nothing typed for datastash (its end runs the Stop hook)
  idle
  type_line "Reply with just the word ok."
  wait_until 'flat | grep -qiE "(^| )ok( |$)"' 120 || say "note: no model reply seen (the Stop hook runs at the turn's end either way)"
  idle; sleep 8
}
HOME_NAME="$(basename "$H")"

# 1. the computer signs in once, in the home folder (the two typed lines)
start home "$H" || exit 1
say "== 1: sign-in in the home folder"
if sign_in "home"; then
  wait_until '[[ -n "$(agents_here)" ]]' 30
  [[ -n "$COMPUTER" ]] || fail "1: the success block names no computer"
  if [[ "$(agents_here)" == "$HOME_NAME" ]]; then pass "1: signed in; the home folder's agent \"$HOME_NAME\" works here"
  else fail "1: agents here after the home sign-in: '$(agents_here)' (want '$HOME_NAME')"; remove_all; exit 1; fi
else remove_all; exit 1; fi
idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null

# 2. every other folder works with 0 typed lines: a new home session, a non-git subfolder, a repo subfolder, a worktree
start home2 "$H" || exit 1
plain_turn
doc="$(doctor_in "$H")"
if grep -qF "this folder is \"$HOME_NAME\"" <<<"$doc"; then pass "home folder: a working agent with no typed line ($doc)"
else fail "home folder: ${doc:-no agent line}"; fi
idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null
for f in "$SUB" "$REPO/src" "$WT"; do
  start "f$(basename "$f")" "$f" || { start home3 "$H" && remove_all; exit 1; }
  plain_turn
  if flat | grep -qiE "Type your email|this folder has no datastash agent|0\.9\.x|older login"; then
    fail "2: a hook line in $f asked for a sign-in or said it has no agent"
  fi
  idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null
done
got="$(agents_here)"
want="$(printf '%s\n' "$HOME_NAME" x work | sort | tr '\n' ' ' | sed 's/ $//')"
if [[ "$got" == "$want" ]]; then pass "2: no typed line in ~/x, the repo's subfolder or its worktree; agents: $got (the worktree and subfolder are the repo's)"
else fail "2: agents here: '$got' (want '$want')"; fi
doc="$(doctor_in "$WT")"
if grep -qF 'this folder is "work"' <<<"$doc"; then pass "2: doctor in the worktree: $doc"
else fail "2: doctor in the worktree: ${doc:-no agent line}"; fi
if [[ "$(no_old_files)" == 0 ]]; then pass "2: no agent key, proof or link file is written"
else fail "2: agent key, proof or link files were written: $(no_old_files)"; fi

start home4 "$H" || exit 1
remove_all
tmux kill-session -t "$T" 2>/dev/null
((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
