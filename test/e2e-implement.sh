#!/usr/bin/env bash
# e2e-implement.sh (XLI-503): the person's typed "datastash implement" in a real interactive Claude Code on a throwaway
# HOME, against getdatastash.com, signed in as the selftest test account through the emailed code (x-live XLI-417: the
# code is read through datastash's selftest door, secret in a file, never printed; the code limit is datastash's own:
# when it is hit, this waits the time datastash names and tries once more, never loosening anything).
#  1. a fresh agent: the person types `datastash sync EMAIL`, then `datastash sync CODE` -> Signed in. Nothing more to do.
#     XLI-635: the typed sync implements DDS for this folder's agent: the confirm says "DDS: implemented for this agent."
#     and, right after it, `datastash dds list` shows a decision on every row (none "not decided yet"), items adopted
#  2. refused: `claude -p "datastash implement"` in the same HOME and folder -> the Not done line, no decision written
#  3. the person types "datastash implement" -> nothing is left: "Nothing to implement: every DDS implementation item is
#     already decided for NAME." on screen, no new summary, and every row's decision is exactly as it was after the sync
# Then this run's agents leave the test account (typed "datastash remove NAME"). Options: E2E_REF (git ref to install; default the
# working tree), E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env), E2E_SELFTEST_SECRET_FILE (default
# /home/xpm/handover/selftest-oauth.secret), E2E_ACCOUNT (default plugin-e2e), E2E_MODEL (default: Claude Code's own).
# Exit 0 PASS, 1 FAIL, 2 can't run. Cleanup: tmux session ends, the throwaway HOME goes to ~/trash.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# XLI-669 fix 2: every direct call of the plugin runs through e2e_fresh.py, as a person's own terminal (no Claude Code
# process above it, even when this e2e runs under an agent's Claude Code); it must be able to do that here
python3 -I "$HERE/e2e_fresh.py" true || { echo "CAN'T RUN: the e2e calls can't be run without a Claude Code process above them"; exit 2; }
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
MODEL_ARGS=()
[[ -n "${E2E_MODEL:-}" ]] && MODEL_ARGS=(--model "$E2E_MODEL")
REAL_HOME="$HOME"
T="ds503-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-503.XXXXXX")"
stop_run_listeners() {  # XLI-606: stop only THIS run's own inbox listeners (python3 .../scripts/datastash listen under this run's unique "$WORK/"), before any remove: a running listener makes its folder an agent again after "dds remove"
  pkill -f "$WORK/.*scripts/datastash listen" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/.*scripts/datastash listen" 2>/dev/null
}
FAILS=0

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; FAILS=$((FAILS + 1)); }
drop_run_notes() {  # drop_run_notes TAG: cleanup, best effort: this run's agents' notes tabs leave the shared account's
  # Agent workbook (test/e2e_server.py drop-notes, the person's own delete), so the workbook's 200-tab cap is never reached
  local tf="$WORK/notes-drop-token.json" out
  [[ -r "$SECRET_FILE" ]] || return 0
  out="$(E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" signin 2>&1 \
    && E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" drop-notes "$1" 2>&1)"
  say "cleanup: $(printf '%s' "$out" | tail -n 1)"
}
cleanup() {
  tmux kill-session -t "$T" 2>/dev/null
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  [[ -n "${NAME:-}" ]] && { drop_run_notes "${NAME:-}" || true; }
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

h="$WORK/person"; NAME="e2e503-$(date +%s)"; dir="$h/code/$NAME"
mkdir -p "$dir" "$h/.claude" && git -C "$dir" init -q
python3 -I - "$h/.claude.json" "$dir" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {sys.argv[2]: {"hasTrustDialogAccepted": True}}}, open(sys.argv[1], "w"))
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
ds() { local bin; bin="$(find "$h/.claude/plugins" -path '*/scripts/datastash' -type f 2>/dev/null | head -n 1)"
  (cd "$dir" && python3 -I "$HERE/e2e_fresh.py" env -i "${BASE_ENV[@]}" CLAUDE_PROJECT_DIR="$dir" python3 -I "$bin" "$@"); }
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

tmux new-session -d -s "$T" -x 220 -y 50 -c "$dir" \
  "env -i PATH='$PATHS' HOME='$h' USER=person LOGNAME=person TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${MODEL_ARGS[*]}"
wait_until 'pane | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "claude did not start"; show_tail; exit 1; }
sleep 4

# 1. sign in (the code limit is datastash's: wait what it says, once)
signed=0
for try in 1 2; do
  idle 60
  type_line "datastash sync $EMAIL"
  if wait_until 'flat | grep -qE "says: (datastash: )?Check your email for a 6-digit code\. Then type just the code here\."' 180; then
    code="$(selftest_code)"; [[ -n "$code" ]] || { fail "the selftest door gave no code"; break; }
    idle 60; type_line "datastash sync $code"; code=""
    wait_until '[[ -e $h/.config/datastash/login.email.json ]] && flat | grep -qF "says: datastash: Signed in. Nothing more to do."' 180 && { signed=1; break; }
    fail "sign-in: no \"Signed in. Nothing more to do.\""; show_tail; break
  elif flat | grep -qF "too many sign-in"; then
    s="$(wait_secs)"; say "datastash's code limit: waiting ${s}s as it says"; sleep "$s"
  else fail "sign-in: no code line"; show_tail; break; fi
done
((signed)) || { say "RESULT: FAIL (not signed in)"; exit 1; }
pass "signed in as the selftest account; agent folder $NAME"
idle 120
wait_until 'ds dds list 2>/dev/null | grep -q "^  - A1:"' 120 || { fail "the agent's DDS rows were not written"; ds dds list | sed 's/^/    | /'; }
# XLI-1285: the sync implements DDS in the background (dds auto), so the signed-in block has no DDS line; wait for it
all_decided() { local l; l="$(ds dds list 2>/dev/null)"; (( $(printf '%s\n' "$l" | grep -cE '^  - [ABC][0-9]+:') >= 18 )) \
  && ! printf '%s\n' "$l" | grep -q 'not decided yet;'; }
wait_until all_decided 150 && pass "the sync implemented DDS in the background: every row decided" \
  || fail "the sync's background implement: rows not all decided"
# decided rows, not undecided ones: C23 is hidden once the estimates-off answer is cached, so the undecided count can
# drop with no decision written (XLI-503 e2e triage, point 4)
before="$(ds dds list 2>/dev/null | grep -E '^  - [ABC][0-9]+:' | grep -vc 'not decided yet;')"
say "decided rows before: $before"
# XLI-635: the sync already implemented DDS for this agent (the evidence step 3 used to read after typed implement)
decisions() { printf '%s\n' "$1" | grep -E '^  - [ABC][0-9]+:' | sed -E 's/^  - ([ABC][0-9]+): ([^;]*).*/\1: \2/'; }
synced="$(ds dds list 2>/dev/null)"
printf '%s\n' "$synced" | sed 's/^/    sync list | /'
s_undecided="$(printf '%s\n' "$synced" | grep -c 'not decided yet;')"
s_rows="$(printf '%s\n' "$synced" | grep -cE '^  - [ABC][0-9]+:')"
s_adopted="$(printf '%s\n' "$synced" | grep -cE '^  - [BC][0-9]+: adopted;')"
if ((s_rows >= 18)) && ((s_undecided == 0)); then pass "after sync, every item has a decision row ($s_rows rows, 0 not decided yet)"
else fail "after sync: rows $s_rows, not decided yet $s_undecided"; fi
((s_adopted >= 1)) && pass "after sync, items adopted for the folder agent ($s_adopted B/C rows adopted)" \
  || fail "after sync: no B/C item adopted"
s_decisions="$(decisions "$synced")"

# 2. refused: a piped (headless) "datastash implement" in the same HOME and folder
p_out="$(cd "$dir" && env -i "${BASE_ENV[@]}" E2E_CLAUDE_ENV_FILE="$CLAUDE_ENV" timeout 300 "$WORK/launch.sh" "$CLAUDE_BIN" -p "datastash implement" ${MODEL_ARGS[*]} 2>&1)"
printf '%s\n' "$p_out" | sed 's/^/    -p | /' | head -n 8
if printf '%s' "$p_out" | grep -qF "Not done: DDS implementation starts only when you type"; then pass "claude -p: the Not done line"
else fail "claude -p: no Not done line"; fi
after_p="$(ds dds list 2>/dev/null | grep -E '^  - [ABC][0-9]+:' | grep -vc 'not decided yet;')"
[[ "$after_p" == "$before" ]] && pass "claude -p: no decision written ($after_p decided, as before)" || fail "claude -p changed decisions ($before -> $after_p decided)"

# 3. the person types it
idle 60
type_line "datastash implement"
if wait_until 'flat | grep -qF "Nothing to implement: every DDS implementation item is already decided for $NAME."' 900 && idle 600; then
  pass "typed implement: nothing is left (the Nothing to implement line)"
else fail "typed implement: no \"Nothing to implement\" line"; show_tail 40; fi
say "screen (last 30 lines):"; show_tail 30
flat | grep -qF "DDS implementation: $NAME" && fail "typed implement: a new summary was shown (items were still open)" \
  || pass "typed implement: no new summary"
list="$(ds dds list 2>/dev/null)"
printf '%s\n' "$list" | sed 's/^/    list | /'
undecided="$(printf '%s\n' "$list" | grep -c 'not decided yet;')"
rows="$(printf '%s\n' "$list" | grep -cE '^  - [ABC][0-9]+:')"
if ((rows >= 18)) && ((undecided == 0)); then pass "every item has a decision row ($rows rows, 0 not decided yet)"
else fail "rows $rows, not decided yet $undecided"; fi
if [[ -n "$s_decisions" && "$(decisions "$list")" == "$s_decisions" ]]; then pass "typed implement changed nothing ($rows decisions as after the sync)"
else fail "typed implement changed decisions"; diff <(printf '%s\n' "$s_decisions") <(decisions "$list") | sed 's/^/    diff | /'; fi

# cleanup: the test account back at rest
idle 120
# (XLI-511, 1.0.79: the uninstall's yes deletes the whole test account; only this run's agents go, by name)
stop_run_listeners
for m in $(ls "$h"/.config/datastash/ 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p'); do
  type_line "datastash remove $m"
  wait_until "flat | tr -d '*' | grep -qF -e '$m is removed from datastash.' -e '\"$m\" is removed from datastash.'" 120 && say "cleanup: $m removed" || say "cleanup: no removed line for $m"
  idle 60
done

((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
