#!/usr/bin/env bash
# e2e-sync-implements.sh (XLI-635, owner 12-03: "it should implement as part of dds sync"): in real interactive Claude
# Code sessions on a throwaway HOME, against getdatastash.com, on its OWN throwaway selftest account (made by the
# read-back sign-in, deleted at the end by the typed /datastash:uninstall yes; never the shared one):
#  1. folder A: the person types `dds sync EMAIL`, then `dds sync CODE` -> "Signed in. Nothing more to do." and the
#     line "DDS: implemented for this agent."; `datastash dds list` there shows a decision on every row (none
#     "not decided yet"); nobody typed dds implement.
#  2. folder B, opened later (its folder agent's first session): within two minutes `datastash dds list` there shows a
#     decision on every row too, again with no typed step.
#  3. no screen line asks the person to type dds implement.
# Cleanup: /datastash:uninstall, yes -> everything deleted (the throwaway account); tmux ends; the HOME goes to ~/trash.
# Options as test/e2e-implement.sh (E2E_REF, E2E_CLAUDE_ENV, E2E_SELFTEST_SECRET_FILE, E2E_MODEL), plus
# E2E_THROWAWAY (the throwaway label; default sync635-<time>). Exit 0 PASS, 1 FAIL, 2 can't run.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# XLI-669 fix 2: every direct call of the plugin runs through e2e_fresh.py, as a person's own terminal (no Claude Code
# process above it, even when this e2e runs under an agent's Claude Code); it must be able to do that here
python3 -I "$HERE/e2e_fresh.py" true || { echo "CAN'T RUN: the e2e calls can't be run without a Claude Code process above them"; exit 2; }
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_THROWAWAY:-sync635-$(date +%s | tail -c 7)}"
[[ "$ACCOUNT" =~ ^[a-z0-9-]{1,32}$ && "$ACCOUNT" != plugin-e2e ]] || { echo "CAN'T RUN: E2E_THROWAWAY must be a throwaway label"; exit 2; }
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
MODEL_ARGS=()
[[ -n "${E2E_MODEL:-}" ]] && MODEL_ARGS=(--model "$E2E_MODEL")
REAL_HOME="$HOME"
T="ds635-$$"; T2="ds635b-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-635.XXXXXX")"
stop_run_listeners() {  # XLI-606: stop only THIS run's own inbox listeners (python3 .../scripts/datastash listen under this run's unique "$WORK/"), before any remove: a running listener makes its folder an agent again after "dds remove"
  pkill -f "$WORK/.*scripts/datastash listen" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/.*scripts/datastash listen" 2>/dev/null
}
FAILS=0

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; FAILS=$((FAILS + 1)); }
cleanup() {
  tmux kill-session -t "$T" 2>/dev/null
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  tmux kill-session -t "$T2" 2>/dev/null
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

h="$WORK/person"; NAME="appa-$(date +%s | tail -c 6)"; dir="$h/code/$NAME"; NAMEB="appb-$(date +%s | tail -c 6)"; dirb="$h/code/$NAMEB"
mkdir -p "$dir" "$dirb" "$h/.claude" && git -C "$dir" init -q && git -C "$dirb" init -q
python3 -I - "$h/.claude.json" "$dir" "$dirb" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {p: {"hasTrustDialogAccepted": True} for p in sys.argv[2:]}}, open(sys.argv[1], "w"))
PY
printf '{"permissions": {"allow": ["Bash", "Read"]}}\n' > "$h/.claude/settings.json"
PATHS="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin"
BASE_ENV=(PATH="$PATHS" HOME="$h" USER=person LOGNAME=person LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false)
env -i "${BASE_ENV[@]}" "$CLAUDE_BIN" plugin marketplace add "$CAT" >/dev/null 2>&1 \
  && env -i "${BASE_ENV[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
  || { fail "plugin not installed"; exit 1; }

pane() { tmux capture-pane -t "$T" -p -J -S -5000 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' '; }
type_line() { tmux send-keys -t "$T" -l -- "$1"; sleep 0.5; tmux send-keys -t "$T" Enter; }
show_tail() { tmux capture-pane -t "$T" -p -J | grep -v '^[[:space:]]*$' | tail -n "${1:-20}" | sed 's/^/    | /'; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.5; done; return 1; }
idle() { local i q=0; for ((i = 0; i < ${1:-600}; i++)); do
  if tmux capture-pane -t "$T" -p | grep -qE "esc to interrupt"; then q=0; else q=$((q + 1)); fi; ((q >= 6)) && return 0; sleep 1; done; return 1; }
dsin() { local d="$1" bin; shift; bin="$(find "$h/.claude/plugins" -path '*/scripts/datastash' -type f 2>/dev/null | head -n 1)"
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" env -i "${BASE_ENV[@]}" CLAUDE_PROJECT_DIR="$d" python3 -I "$bin" "$@"); }
ds() { dsin "$dir" "$@"; }
decided_all() {  # decided_all DIR: every row of that folder's agent has a decision (>= 18 rows, 0 "not decided yet")
  local l r u; l="$(dsin "$1" dds list 2>/dev/null)"; r="$(printf '%s\n' "$l" | grep -cE '^  - [ABC][0-9]+:')"
  u="$(printf '%s\n' "$l" | grep -c 'not decided yet')"; ((r >= 18 && u == 0)); }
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
wait_secs() {  # the wait datastash's code-limit line names ("Try again in 12 minutes."), in seconds (+30)
  flat | grep -oE 'Try again in [0-9]+ (second|minute|hour)s?' | tail -n 1 | python3 -I -c '
import re, sys
m = re.search(r"(\d+) (second|minute|hour)", sys.stdin.read() or "")
print((int(m.group(1)) * {"second": 1, "minute": 60, "hour": 3600}[m.group(2)] + 30) if m else 600)'
}


say "throwaway account \"$ACCOUNT\": made by the read-back sign-in"
E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$WORK/x-server-token.json" \
  python3 -I "$HERE/e2e_server.py" signin >/dev/null 2>&1 || { fail "the throwaway account could not be made"; exit 1; }
start_cc() {  # start_cc SESSION DIR
  tmux new-session -d -s "$1" -x 220 -y 50 -c "$2" \
    "env -i PATH='$PATHS' HOME='$h' USER=person LOGNAME=person TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${MODEL_ARGS[*]}"
}
start_cc "$T" "$dir"
wait_until 'pane | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "claude did not start"; show_tail; exit 1; }
sleep 4

# 1. the typed sync in folder A
signed=0
for try in 1 2; do
  idle 60
  type_line "dds sync $EMAIL"
  if wait_until 'flat | grep -qE "says: (datastash: )?Check your email for a 6-digit code\. Then type just the code here\."' 180; then
    code="$(selftest_code)"; [[ -n "$code" ]] || { fail "the selftest door gave no code"; break; }
    idle 60; type_line "dds sync $code"; code=""
    wait_until '[[ -e $h/.config/datastash/login.email.json ]] && flat | grep -qF "says: datastash: Signed in. Nothing more to do."' 180 && { signed=1; break; }
    fail "sign-in: no \"Signed in. Nothing more to do.\""; show_tail; break
  elif flat | grep -qF "too many sign-in"; then
    s="$(wait_secs)"; say "datastash's code limit: waiting ${s}s as it says"; sleep "$s"
  else fail "sign-in: no code line"; show_tail; break; fi
done
((signed)) || { say "RESULT: FAIL (not signed in)"; exit 1; }
pass "folder A signed in by the typed dds sync"
idle 60
say "screen after the code (last 14 lines):"; show_tail 14
flat | grep -qF "DDS: implemented for this agent." && pass "the sync's confirm says: DDS: implemented for this agent." \
  || fail "no DDS line in the sync's confirm"
if decided_all "$dir"; then pass "folder A: every DDS row decided, with no typed dds implement"
else fail "folder A: rows not all decided"; ds dds list | sed 's/^/    A list | /'; fi
ds dds list 2>/dev/null | sed 's/^/    A list | /'

# 2. folder B opened later: its first session
start_cc "$T2" "$dirb"
T_SAVE="$T"; T="$T2"
wait_until 'pane | grep -qE "for shortcuts|shift\+tab"' 60 || fail "claude did not start in folder B"
if wait_until 'decided_all "$dirb"' 150; then pass "folder B (opened later): every DDS row decided at its first session, with no typed step"
else fail "folder B: rows not all decided"; fi
dsin "$dirb" dds list 2>/dev/null | sed 's/^/    B list | /'
flat | tr -d '*' | grep -qiE 'type "?(dds|datastash) implement' && fail "folder B's screen asks to type dds implement" || pass "folder B: no line asks to type dds implement"
tmux kill-session -t "$T2" 2>/dev/null
T="$T_SAVE"
flat | tr -d '*' | grep -qiE 'type "?(dds|datastash) implement' && fail "folder A's screen asks to type dds implement" || pass "folder A: no line asks to type dds implement"

# cleanup: the throwaway account deleted by the typed uninstall's yes
stop_run_listeners
idle 60; type_line "/datastash:uninstall"
if wait_until 'flat | grep -qF -e "Do you want to delete everything for all of your agents?"' 120; then
  idle 60; type_line "yes"
  wait_until 'flat | grep -qF "Everything in datastash is deleted"' 300 && pass "cleanup: the throwaway account is deleted" \
    || { fail "cleanup: no deleted line"; show_tail 20; }
else fail "cleanup: no uninstall question"; show_tail 20; fi

((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
