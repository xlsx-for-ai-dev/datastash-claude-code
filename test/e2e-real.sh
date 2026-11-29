#!/usr/bin/env bash
# e2e-real.sh: the REAL end-to-end gate for every datastash plugin release (owner 11-24; brought to the current tester
# path by XLI-487, 11-29). Real interactive Claude Code sessions (logged in with a long-lived token, env only) on
# throwaway HOMEs, against prod (https://getdatastash.com), with the plugin from the published marketplace (or a tag or
# candidate, below), signed in the way a tester signs in today: "/datastash:install <email>", then the emailed 6-digit
# code typed as "datastash sync CODE". The code comes from datastash's selftest door for one fixed test account
# (E2E_ACCOUNT, default plugin-e2e, address selftest-oauth-<account>@example.invalid); no inbox is read.
#
# The matrix (a computer = one throwaway HOME; both share the one test account):
#   C  computer A, a repo folder ~/code/<FOLDER> (FOLDER carries this run's time, so no earlier run's name is in the way):
#      the published plugin installs; the "/datastash:install" hint reads "[email]"; "/datastash:install notanemail"
#      gets the one short line and installs nothing; the example address (install and sync forms) gets "That's the
#      example address" and asks for no code; "/datastash:install <test email>" shows "Check your email for a 6-digit
#      code"; the code signs the computer in and shows "datastash: Done."; no line sends the person to /mcp or
#      Authenticate or asks for a name; the agent registered itself with the folder's name.
#   D  computer A, a FRESH session (the sign-in from C reused; no new code):
#      no Authenticate / sign-in / /mcp line; the connector is loaded (its /mcp row is only looked at);
#      D-tab: the agent writes one row to a new tab (per-run name) with the connector tools only and reads it back,
#      with no clean-sessions refusal and no ask to reset or rename; the server has the row (read back by the datastash
#      command). This is where 1.0.56 fails (XLI-472: tab write refused) and 1.0.59+ passes.
#      D-cmd: the datastash command writes a row to a second new tab and reads it back (datastash api).
#      D-doctor: "0 problems", the version line ok, the connector line says it loads. D-dds: "datastash dds list" shows
#      the checklist. D-status: status-set (doing + one ask), read back with status --all.
#   U  computer B starts on the previous published tag (E2E_OLD_TAG, default the highest tag below the target) from a
#      local copy of the catalog pinned to it; then the catalog moves to the target (what a release does):
#      when the target is the newest release tag, the old copy updates ITSELF at the next session start (self-update)
#      and the start after says "datastash updated to vX"; otherwise (an older tag or a candidate, which self-update
#      never moves to) the person's "/plugin marketplace update datastash" moves it. Either way B now runs the target.
#   E  computer B (the updated copy), the same folder name, the same account: its own "/datastash:install <email>" and
#      code (the second and last code of the run); the agent takes the next free name "<FOLDER>-2" with no question;
#      B's status --all lists both computers' agents.
#   Z  cleanup, pass or fail: "/datastash:uninstall all" and the typed "remove all N" from a signed-in computer of this
#      run, so the test account is left with no agents; the tmux sessions end, the HOMEs go to ~/trash.
# Every permission dialog is answered Yes only for a datastash tool (the connector's tools are allowed in the HOMEs'
# settings as a person's Yes would); any other tool is refused (Esc) and fails the step. claude.ai connectors are off in
# the throwaway HOMEs (ENABLE_CLAUDEAI_MCP_SERVERS=false), so no step reaches any account but the test one.
#
# The code limit: the selftest door gives at most 5 codes an hour per email (never loosened here). A run asks for 2
# (C and E); D reuses C's sign-in and U needs none. The harness records each code it asks for (E2E_CODE_LEDGER, default
# ~/.local/state/datastash-e2e/email-codes, one time per line) and, before it starts, waits until its 2 fit in the
# rolling hour (E2E_BUDGET_WAIT=0: stop instead). A refusal anyway ("slow_down") FAILs naming the limit.
#
# What to test (default: the published pin in this checkout's .claude-plugin/marketplace.json, installed from the
# published marketplace as the README says):
#   E2E_TAG=v1.0.56          a release tag instead (from a local catalog pinned to that tag's commit; the plugin still
#                            comes from GitHub). Self-update is held off on A so the tag stays under test.
#   E2E_CANDIDATE=<ref>      a pushed branch or tag of the plugin repo, before it is released (the same way).
# Inputs (files, never printed): E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env, CLAUDE_CODE_OAUTH_TOKEN=...),
#   E2E_SELFTEST_SECRET_FILE (default /home/xpm/handover/selftest-oauth.secret). No code, key or token is ever printed;
#   the test email shows as <test email>.
# Options: E2E_ACCOUNT, E2E_MODEL (a --model for the sessions), E2E_OLD_TAG, E2E_LOG (default
#   ~/x/ops/proofs/plugin-e2e-real-<UTC time>-<pid>.log), E2E_KEEP=1 (say where the HOMEs went in ~/trash).
# The result is recorded per release (README, "Releasing"): plugin-<version>-e2e-real.md in ~/x/ops/proofs, naming the
# log, the result line, and the triage of each FAIL.
# Exit 0 PASS, 1 FAIL (the summary names the first failing step), 2 can't run here.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
CODE_LEDGER="${E2E_CODE_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/email-codes}"
CODES_PER_HOUR=5 CODES_NEEDED=2
RS="r$(date -u +%m%d%H%M)"
FOLDER="e2eapp-$RS"
TAB_C="e2ec$(date -u +%m%d%H%M%S)" TAB_D="e2ed$(date -u +%m%d%H%M%S)"
RUN="dsreal-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-real.XXXXXX")"
FAILS=0 T="" N=0 CLEANED=0 SIGNED=""
RESULTS=()

E2E_LOG="${E2E_LOG:-$REAL_HOME/x/ops/proofs/plugin-e2e-real-$(date -u +%Y%m%d-%H%M%SZ)-$$.log}"
mkdir -p "$(dirname "$E2E_LOG")" && touch "$E2E_LOG" || { echo "CAN'T RUN: the log $E2E_LOG can't be written"; exit 2; }
exec > >(tee -a "$E2E_LOG") 2>&1

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; RESULTS+=("PASS  $*"); }
fail() { say "FAIL $*"; RESULTS+=("FAIL  $*"); FAILS=$((FAILS + 1)); }

cleanup() {
  local s
  trap - EXIT
  ((CLEANED)) || [[ -z "$SIGNED" ]] || cleanup_agents "${SIGNED##* }" "cleanup (the run stopped early)" || true
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  mkdir -p "$REAL_HOME/trash"
  mv "$WORK" "$REAL_HOME/trash/" 2>/dev/null && [[ "${E2E_KEEP:-0}" == 1 ]] && say "throwaway HOMEs kept in $REAL_HOME/trash/$(basename "$WORK")"
  say "log: $E2E_LOG"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
curl -fsS -o /dev/null --max-time 20 https://getdatastash.com/.well-known/oauth-authorization-server \
  || { echo "CAN'T RUN: getdatastash.com does not answer"; exit 2; }
[[ -r "$SECRET_FILE" ]] || { echo "CAN'T RUN: no selftest secret file ($SECRET_FILE)"; exit 2; }
[[ -r "$CLAUDE_ENV" ]] && grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' "$CLAUDE_ENV" \
  || { echo "CAN'T RUN: no Claude login file ($CLAUDE_ENV); every step needs a model turn"; exit 2; }
say "Claude login: from $CLAUDE_ENV (env only, never printed); Claude Code $("$CLAUDE_BIN" --version 2>/dev/null | head -n 1)"

# --- what is tested: the published pin (default), a release tag, or a pushed candidate.
git -C "$REPO" fetch -q --tags "$(git -C "$REPO" remote | head -n 1)" 2>/dev/null
vt() { python3 -I -c 'import sys; print(".".join("%05d" % int(x) for x in sys.argv[1].lstrip("v").split(".")))' "$1"; }
tag_sha() { git -C "$REPO" rev-parse --verify --quiet "$1^{commit}"; }
version_at() { git -C "$REPO" show "$1:plugins/datastash/.claude-plugin/plugin.json" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["version"])'; }
NEWEST_TAG="$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort | tail -n 1 | cut -d' ' -f2)"
PUBLISHED_REF="$(python3 -I -c 'import json,sys; print(next(p for p in json.load(open(sys.argv[1]))["plugins"] if p["name"]=="datastash")["source"]["ref"])' "$REPO/.claude-plugin/marketplace.json")"
if [[ -n "${E2E_CANDIDATE:-}" ]]; then
  git -C "$REPO" fetch -q "$(git -C "$REPO" remote | head -n 1)" "$E2E_CANDIDATE" 2>/dev/null
  TARGET_SHA="$(git -C "$REPO" rev-parse --verify --quiet 'FETCH_HEAD^{commit}')" || { echo "CAN'T RUN: candidate $E2E_CANDIDATE is not on the remote"; exit 2; }
  TARGET_REF="$E2E_CANDIDATE" FROM=local
elif [[ -n "${E2E_TAG:-}" ]]; then
  TARGET_SHA="$(tag_sha "$E2E_TAG")" || { echo "CAN'T RUN: no tag $E2E_TAG"; exit 2; }
  TARGET_REF="$E2E_TAG" FROM=local
else
  TARGET_REF="$PUBLISHED_REF" TARGET_SHA="$(tag_sha "$PUBLISHED_REF")" FROM=published
fi
TARGET_VERSION="$(version_at "$TARGET_SHA")"
[[ "$TARGET_REF" == "$NEWEST_TAG" ]] && SELF_UPDATES=1 || SELF_UPDATES=0  # self-update moves only to the newest tag
OLD_TAG="${E2E_OLD_TAG:-$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort \
  | awk -v v="$(vt "$TARGET_VERSION")" '$1 < v' | tail -n 1 | cut -d' ' -f2)}"
OLD_SHA="$(tag_sha "$OLD_TAG")" || { echo "CAN'T RUN: no previous tag ($OLD_TAG)"; exit 2; }
say "target: $TARGET_REF at ${TARGET_SHA:0:7} (plugin $TARGET_VERSION), installed from $([[ $FROM == published ]] && echo "the published marketplace $MARKET" || echo "a local catalog pinned to it")"
say "update step: $OLD_TAG -> $TARGET_VERSION by $([[ $SELF_UPDATES == 1 ]] && echo "self-update at session start" || echo "the typed /plugin marketplace update (self-update moves only to the newest tag, $NEWEST_TAG)")"
say "run: folder ~/code/$FOLDER, tabs $TAB_C (connector) and $TAB_D (datastash command), test account \"$ACCOUNT\""

# --- the code budget: this harness's own code requests of the last hour, before anything asks for one.
codes_last_hour() {
  python3 -I -c 'import sys, time
n = time.time()
try:
    print(" ".join(l.strip() for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < 3600))
except OSError:
    print("")' "$CODE_LEDGER"
}
budget_wait() {
  local ts used wait_s
  ts="$(codes_last_hour)"; read -r -a ts <<<"$ts"; used=${#ts[@]}
  if ((used + CODES_NEEDED > CODES_PER_HOUR)); then
    wait_s=$(( ts[used + CODES_NEEDED - CODES_PER_HOUR - 1] + 3600 - $(date +%s) + 15 ))
    [[ "${E2E_BUDGET_WAIT:-1}" == 1 ]] || { say "code budget: $used codes asked in the last hour (limit $CODES_PER_HOUR), $CODES_NEEDED needed; E2E_BUDGET_WAIT=0, so no wait"; return 1; }
    say "code budget: $used codes asked in the last hour (limit $CODES_PER_HOUR), $CODES_NEEDED needed: waiting ${wait_s}s"
    sleep "$wait_s"
  fi
  say "code budget: $CODES_NEEDED codes needed; $(codes_last_hour | wc -w) asked by this harness in the last hour (limit $CODES_PER_HOUR an email)"
}
budget_wait || { echo "CAN'T RUN: the code budget (above)"; exit 2; }
note_code() { mkdir -p "$(dirname "$CODE_LEDGER")"; date +%s >> "$CODE_LEDGER"; }

# --- catalogs: the published one, or a local copy pinned to a commit (an older tag, a candidate, the update step).
pinned_catalog() {  # pinned_catalog <dir> <ref> <sha>
  mkdir -p "$1/.claude-plugin"
  python3 -I - "$REPO/.claude-plugin/marketplace.json" "$1/.claude-plugin/marketplace.json" "$2" "$3" <<'PY'
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"].update(ref=sys.argv[3], sha=sys.argv[4])
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
}
TARGET_CATALOG="$MARKET"
if [[ "$FROM" == local ]]; then pinned_catalog "$WORK/catalog-target" "$TARGET_REF" "$TARGET_SHA"; TARGET_CATALOG="$WORK/catalog-target"; fi

# --- the launcher: a clean env per session; the Claude token is read and exported inside the session only.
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

pane() { tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
screen() { tmux capture-pane -t "$T" -p -J 2>/dev/null; }
# Claude Code puts a line a hook blocked back in the input box: clear it first, as a person would
type_line() { tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" -l -- "$1"; sleep 0.7; tmux send-keys -t "$T" Enter; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-14}" | sed "s/$EMAIL/<test email>/g; s/^/    | /"; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.3; done; return 1; }
idle() {  # the model's turn is over: no "esc to interrupt" for 5 s running (a datastash dialog answered meanwhile)
  local i quiet=0
  for ((i = 0; i < 300; i++)); do
    dialog
    if screen | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 5)) && return 0
    sleep 1
  done
  return 1
}
dialog() {  # a permission dialog on screen: Yes for a datastash tool, else Esc (and the step fails)
  screen | grep -qE "Do you want to proceed|❯ 1\. Yes" || return 0
  if screen | grep -qiE "datastash"; then tmux send-keys -t "$T" Enter; say "a datastash permission dialog: answered Yes"
  else say "a permission dialog for a tool outside datastash, refused:"; show_tail 8; tmux send-keys -t "$T" Escape; fail "${STEP:-?}: the agent asked for a tool outside datastash"; fi
  sleep 1
}
seen() { pane | tr -s ' \t\n' ' ' | grep -oF -- "$1" | wc -l; }
after_typed() {  # what the person sees after a typed line: every line from the typed one to the prompt box
  pane | awk -v t="$1" 'index($0, t) { buf=""; on=1 } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | grep -v '^[[:space:]]*$' | grep -vE '^[─━ ]+$|for shortcuts|shift\+tab|^ *❯ *$' | head -n 25 | sed "s/$EMAIL/<test email>/g; s/^/    > /"
}
selftest_code() {
  python3 -I - "$SECRET_FILE" "$ACCOUNT" <<'PY'
import json, sys, time, urllib.request
sec = open(sys.argv[1]).read().strip()
for _ in range(40):
    r = urllib.request.Request("https://getdatastash.com/api/v1/selftest/email-code", data=b"{}", method="POST", headers={
        "content-type": "application/json", "x-datastash-selftest-secret": sec, "x-datastash-selftest-account": sys.argv[2]})
    try:
        with urllib.request.urlopen(r, timeout=20) as f:
            code = json.loads(f.read()).get("code")
    except Exception:  # noqa: BLE001  the door said no or did not answer: try again shortly
        code = None
    if isinstance(code, str) and code.isdigit():
        print(code)
        break
    time.sleep(0.5)
PY
}

installed() {  # installed <HOME> version|path: the installed datastash copy, from Claude Code's own list
  python3 -I -c 'import json,sys
d = json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]
e = d[-1] if isinstance(d, list) else d
print(e.get("version" if sys.argv[2] == "version" else "installPath", ""))' "$1/.claude/plugins/installed_plugins.json" "$2" 2>/dev/null
}
hold_self_update() {  # hold_self_update <HOME>: this hour's check counts as done, so the copy under test stays as it is
  mkdir -p "$1/.config/datastash/state"
  printf '{"checked_at": %s, "result": "current"}\n' "$(date +%s)" > "$1/.config/datastash/state/self-update.json"
}
make_computer() {  # make_computer <id> <user> <device name> <catalog>: a fresh HOME, the plugin installed, one repo folder
  local id="$1" h="$WORK/$1/home"
  local dir="$h/code/$FOLDER"
  mkdir -p "$dir" "$h/.claude" && git -C "$dir" init -q
  python3 -I - "$h/.claude.json" "$dir" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {sys.argv[2]: {"hasTrustDialogAccepted": True}}}, open(sys.argv[1], "w"))
PY
  # the datastash connector's tools may run without a dialog (the person would answer Yes); anything else asks
  printf '{"permissions": {"allow": ["mcp__plugin_datastash_datastash"]}}\n' > "$h/.claude/settings.json"
  local E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$h")
  "${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$4" >/dev/null 2>&1 \
    && "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
    || { fail "$id: the plugin did not install from $4"; return 1; }
  eval "H_$id='$h' D_$id='$dir' U_$id='$2' C_$id='$3'"
  say "$id: fresh HOME, user $2, computer \"$3\", folder ~/code/$FOLDER, plugin $(installed "$h" version) installed from ${4/$WORK/<run>}"
}
start() {  # start <id>: a fresh interactive session in that computer's folder
  local id="$1" h d u c
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  N=$((N + 1)); T="$RUN-$N"
  tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" \
    "env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  wait_until 'screen | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "$id: session $N did not start"; show_tail; return 1; }
  sleep 12
}
stop() { type_line "/exit"; local i; for ((i = 0; i < 15; i++)); do tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; tmux kill-session -t "$T" 2>/dev/null; }
codes_asked() { ls "$1"/.config/datastash/state/email-code-*.json 2>/dev/null | wc -l; }
ds() {  # ds <id> ARGS...: the installed plugin's datastash command, as that computer's agent session runs it
  local id="$1" h d u c; shift
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" python3 "$(installed "$h" path)/scripts/datastash" "$@")
}
agents_here() { ls "$1"/.config/datastash/ 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p' | tr '\n' ' '; }
workbook_of() { ds "$1" status 2>&1 | grep -oE 'workbook [0-9a-f-]{36}' | head -n 1 | cut -d' ' -f2; }
rows_have() {  # rows_have <id> <tab> <key> <note>: the server's rows of that tab (read by the datastash command) hold it
  local wb out; wb="$(workbook_of "$1")"
  out="$(ds "$1" api GET "/api/v1/agent/rows?workbook_id=$wb&tab=$2" 2>&1)"
  sed 's/^/    | /' <<<"$out" | cut -c1-400 | head -n 6
  python3 -I -c 'import json,re,sys
m = re.search(r"^\{.*\}$", sys.stdin.read(), re.M)
rows = json.loads(m.group(0)).get("rows", []) if m else []
sys.exit(0 if any(r.get("cells", {}).get("key") == sys.argv[1] and r.get("cells", {}).get("note") == sys.argv[2] for r in rows) else 1)' "$3" "$4" <<<"$out"
}

signin_typed() {  # signin_typed <id> <step>: "/datastash:install <test email>", then the code from the selftest door
  local id="$1" tag="$2" h first="/datastash:install $EMAIL"; eval "h=\$H_$id"
  local before; before="$(codes_asked "$h")"
  idle; type_line "$first"; note_code
  if wait_until "[[ \$(codes_asked $h) -gt $before ]]" 120; then pass "$tag: \"/datastash:install <test email>\" asked datastash for a code"
  else fail "$tag: \"/datastash:install <test email>\" asked for no code"; show_tail; return 1; fi
  if wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 60; then pass "$tag: shown \"Check your email for a 6-digit code. Then type datastash sync CODE here.\""
  else fail "$tag: the check-your-email line is not shown"; show_tail; fi
  idle; say "$tag: what the person sees:"; after_typed "$first"
  if pane | grep -qiE "slow_down|too many codes"; then fail "$tag: datastash refused the code (the 5-codes-an-hour limit; wait and run again)"; return 1; fi
  local code; code="$(selftest_code)"
  [[ -n "$code" ]] || { fail "$tag: the selftest door gave no code"; return 1; }
  type_line "datastash sync $code"; code=""
  if wait_until "[[ -e $h/.config/datastash/login.email.json ]]" 120; then pass "$tag: the code signed this computer in"; SIGNED="$SIGNED $id"
  else fail "$tag: not signed in after the code"; show_tail; return 1; fi
  wait_until 'pane | grep -qF "says: datastash: Done."' 90 && pass "$tag: shown \"datastash: Done. ...\"" || { fail "$tag: Done. not shown"; show_tail; }
  idle; sleep 3
  say "$tag: what the person sees after typing datastash sync <code>:"; after_typed "datastash sync " | sed -E 's/datastash sync [0-9]{6}/datastash sync <code>/'
  if pane | grep -E "says:|^[[:space:]]*●" | grep -qiE "/mcp|Authenticate|what name|which name|name for"; then
    fail "$tag: a line sends the person to /mcp or Authenticate, or asks for a name"; pane | grep -E "says:|^[[:space:]]*●" | grep -iE "/mcp|Authenticate|name" | sed 's/^/    | /'
  else pass "$tag: no line asks for /mcp, Authenticate or a name"; fi
}

step_C() {
  STEP=C; say "===== C: install and sign-in lines, computer A"
  make_computer A tester-a "e2e-laptop-a" "$TARGET_CATALOG" || return 1
  local v; v="$(installed "$H_A" version)"
  [[ "$v" == "$TARGET_VERSION" ]] && pass "C: plugin $v installed" || { fail "C: installed $v, wanted $TARGET_VERSION"; return 1; }
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A || return 1
  tmux send-keys -t "$T" -l -- "/datastash:install"; sleep 3
  local hint; hint="$(screen | grep -F "/datastash:install" | tr -s ' ' | head -n 3)"
  grep -qF "[email]" <<<"$hint" || { tmux send-keys -t "$T" " "; sleep 2; hint="$(screen | grep -F "/datastash:install" | tr -s ' ' | head -n 3)"; }
  say "C hint: the input shows:"; sed 's/^/    > /' <<<"$hint"
  grep -qF "[email]" <<<"$hint" && pass "C: the hint for the install command reads [email]" || fail "C: no [email] hint shown"
  tmux send-keys -t "$T" C-u; sleep 1; tmux send-keys -t "$T" Escape; sleep 1

  local h="$H_A" n0; n0="$(codes_asked "$h")"
  type_line "/datastash:install notanemail"
  if wait_until 'pane | grep -qE "Type (\\*\\*|\")?/datastash:install you@email.com(\\*\\*|\")? to install and sign in"' 60; then
    pass "C: \"/datastash:install notanemail\" gets the one short line"
  else fail "C: \"/datastash:install notanemail\": the short line is not shown"; show_tail; fi
  idle; say "C: what the person sees:"; after_typed "/datastash:install notanemail"
  [[ -z "$(agents_here "$h")" ]] && pass "C: nothing installed for \"notanemail\"" || fail "C: an agent key appeared: $(agents_here "$h")"
  local line c0
  for line in "/datastash:install you@email.com" "datastash sync you@email.com"; do
    idle; c0="$(seen "That's the example address")"
    type_line "$line"
    if wait_until '[[ $(seen "That'"'"'s the example address") -gt '"$c0"' ]]' 60; then pass "C: \"$line\" gets \"That's the example address...\""
    else fail "C: \"$line\": the example-address line is not shown"; show_tail; fi
    idle; say "C: what the person sees:"; after_typed "$line"
  done
  [[ "$(codes_asked "$h")" == "$n0" ]] && pass "C: no code was asked for by the three lines above" || fail "C: a code was asked for ($(codes_asked "$h") requests)"

  signin_typed A "C install+email" || { stop; return 1; }
  local names; names="$(agents_here "$h")"
  [[ "$names" == "$FOLDER " ]] && pass "C: the agent registered itself with the folder's name \"$FOLDER\"" \
    || fail "C: agent key files here: \"$names\" (wanted \"$FOLDER\")"
  stop
}

step_D() {
  STEP=D; say "===== D: after the sign-in, computer A, a fresh session (C's sign-in reused, no new code)"
  [[ -n "${H_A:-}" && -e "$H_A/.config/datastash/login.email.json" ]] || { fail "D: computer A is not signed in (C failed)"; return 1; }
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A || return 1
  sleep 5
  if screen | grep -E "says:|^[[:space:]]*●|MCP" | grep -qiE "Authenticate|needs auth|needs sign-in|/mcp"; then
    fail "D: the fresh session shows an Authenticate / sign-in / /mcp line"; screen | grep -iE "Authenticate|needs|/mcp" | head -n 5 | sed 's/^/    | /'
  else pass "D: the fresh session shows no Authenticate, sign-in or /mcp line"; fi
  idle; type_line "/mcp"; sleep 4
  local row; row="$(screen | grep -oE "plugin:datastash:datastash.*" | head -n 1 | tr -s ' ')"
  tmux send-keys -t "$T" Escape; sleep 1
  if grep -qE "connected|[0-9]+ tools?" <<<"$row" && ! grep -qiE "sign-in|auth|failed" <<<"$row"; then pass "D: the connector is loaded in the fresh session (looked at only; /mcp row: $row)"
  else fail "D: the connector is not loaded in the fresh session (/mcp row: ${row:-none})"; fi

  STEP=D-tab; idle
  local p="Using only the datastash connector tools (load them with ToolSearch if they are deferred; no Bash), write one row with key proof-1 and note hello-e2e to a new tab named $TAB_C in this agent's own datastash workbook, then read that row back from datastash and reply with exactly: READBACK <key> <note>."
  type_line "$p"
  local i
  for ((i = 0; i < 60; i++)); do
    sleep 5; dialog
    pane | grep -qE "READBACK proof-1 hello-e2e" && break
    ((i > 3)) && ! screen | grep -qE "esc to interrupt" && break
  done
  idle
  local readback=0; pane | grep -qE "^[[:space:]]*(●[[:space:]]*)?READBACK proof-1 hello-e2e[[:space:].]*$" && readback=1  # the reply itself
  say "D-tab: what the person sees:"; after_typed "Using only the datastash" | tail -n 20
  pane | grep -oE "mcp__plugin_datastash_datastash__[a-z_]+|datastash:datastash - [a-z_]+" | sort -u | head -n 8 | sed 's/^/    tool used: /'
  if pane | grep -qiE "Clean sessions is on|hand this to a subagent"; then fail "D-tab: clean sessions refused a main-session call"; else pass "D-tab: no clean-sessions refusal"; fi
  if pane | grep -iE "reset the agent|different agent name|another name|tied to another session|new name" | grep -vF "Using only" | grep -q .; then
    fail "D-tab: the agent asked the person to reset or rename"; pane | grep -iE "reset|another name|different agent name|tied to another" | grep -vF "Using only" | head -n 4 | sed 's/^/    | /'
  else pass "D-tab: the agent never asked the person to reset or rename"; fi
  stop
  say "D-tab: the server's rows of $TAB_C (read by the datastash command):"
  if rows_have A "$TAB_C" proof-1 hello-e2e && ((readback)); then
    pass "D-tab: the agent wrote one row to the new tab $TAB_C with the connector tools, read it back, and the server has it"
  else fail "D-tab: the tab write: the agent's READBACK $( ((readback)) && echo shown || echo 'not shown'), the row on the server: $(rows_have A "$TAB_C" proof-1 hello-e2e >/dev/null && echo yes || echo no) (XLI-472)"; fi

  STEP=D-cmd; say "D-cmd: one row written to $TAB_D and read back with the datastash command (datastash api)"
  local wb out; wb="$(workbook_of A)"
  out="$(printf '{"workbook_id": "%s", "tab": "%s", "row": {"key": "cmd-1", "note": "hello-cmd"}}' "$wb" "$TAB_D" | ds A api POST /api/v1/agent/rows - 2>&1)"
  sed 's/^/    | /' <<<"$out" | cut -c1-400 | head -n 4
  grep -qE '"inserted": ?1' <<<"$out" && pass "D-cmd: the datastash command saved 1 row to $TAB_D" || fail "D-cmd: the datastash command did not save the row"
  sleep 2
  rows_have A "$TAB_D" cmd-1 hello-cmd && pass "D-cmd: the row reads back through the datastash command" || fail "D-cmd: the row does not read back"

  STEP=D-doctor; say "D-doctor: datastash doctor:"; out="$(ds A doctor 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 40
  grep -qiE "(^|[^0-9])0 problems" <<<"$out" && pass "D-doctor: 0 problems" || fail "D-doctor: doctor does not say 0 problems"
  grep -qE "^ok: version: this session runs datastash $TARGET_VERSION" <<<"$out" && pass "D-doctor: the version line is ok ($TARGET_VERSION)" || fail "D-doctor: the version line is not ok"
  grep -i "connector" <<<"$out" | grep -qiE "load" && pass "D-doctor: the connector line says it loads" || fail "D-doctor: the connector line does not say it loads"
  STEP=D-dds; say "D-dds: datastash dds list:"; out="$(ds A dds list 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 20
  [[ -n "$out" ]] && ! grep -qiE "^error|not signed in|usage:|no agent here|Traceback" <<<"$out" && pass "D-dds: dds list shows the checklist" || fail "D-dds: dds list"
  STEP=D-status; say "D-status: status-set (doing + one ask), then read back:"
  out="$(printf '{"doing": "e2e run %s", "asks": ["e2e ask: is the tab there?"]}' "$RS" | ds A status-set - 2>&1)"; sed 's/^/    | /' <<<"$out"
  sleep 8
  out="$(ds A status --all 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 20
  grep -qF "e2e run $RS" <<<"$out" && pass "D-status: the status set is read back" || fail "D-status: the status set is not in status --all"
  grep -qF "is the tab there" <<<"$out" && pass "D-status: the ask shows in the status list" || fail "D-status: the ask is not in the status list"
}

step_U() {
  STEP=U; say "===== U: computer B starts on $OLD_TAG, then the catalog moves to $TARGET_REF"
  local cat="$WORK/catalog-B" v
  pinned_catalog "$cat" "$OLD_TAG" "$OLD_SHA"
  make_computer B tester-b "e2e-desktop-b" "$cat" || return 1
  v="$(installed "$H_B" version)"
  [[ "$v" == "${OLD_TAG#v}" ]] && pass "U: $OLD_TAG installed on B" || { fail "U: installed $v, wanted ${OLD_TAG#v}"; return 1; }
  hold_self_update "$H_B"
  pinned_catalog "$cat" "$TARGET_REF" "$TARGET_SHA"  # the release: the catalog now pins the target
  if ((SELF_UPDATES)); then
    printf '{"checked_at": 0}\n' > "$H_B/.config/datastash/state/self-update.json"  # the hour has passed
    start B || return 1
    local i r=""
    for ((i = 0; i < 300; i++)); do
      r="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("result",""))' "$H_B/.config/datastash/state/self-update.json" 2>/dev/null)"
      [[ -n "$r" && "$r" != checking ]] && break
      sleep 1
    done
    stop
    [[ "$r" == updated ]] && pass "U: self-update at session start: result updated" || { fail "U: self-update at session start: result \"${r:-none}\", wanted updated"; return 1; }
    start B || return 1
    v="$(installed "$H_B" version)"
    [[ "$v" == "$TARGET_VERSION" ]] && pass "U: B runs $v after the self-update" || fail "U: after self-update B has $v, wanted $TARGET_VERSION"
    wait_until "pane | grep -qF 'datastash updated to v$TARGET_VERSION'" 30 && pass "U: the next start said \"datastash updated to v$TARGET_VERSION\"" \
      || fail "U: \"datastash updated to v$TARGET_VERSION\" not shown"
  else
    start B || return 1
    idle; type_line "/plugin marketplace update datastash"
    wait_until "[[ \"\$(installed $H_B version)\" == $TARGET_VERSION ]]" 180
    v="$(installed "$H_B" version)"
    [[ "$v" == "$TARGET_VERSION" ]] && pass "U: \"/plugin marketplace update datastash\": $OLD_TAG -> $v" || { fail "U: after the marketplace update B has $v, wanted $TARGET_VERSION"; show_tail; }
    stop; hold_self_update "$H_B"; start B || return 1
  fi
}

step_E() {
  STEP=E; say "===== E: second computer B (the updated copy), the same folder name, the same account"
  [[ -n "${T:-}" ]] && tmux has-session -t "$T" 2>/dev/null && [[ "$T" == "$RUN-$N" && -n "${H_B:-}" ]] || { fail "E: computer B has no session (U failed)"; return 1; }
  local v; v="$(installed "$H_B" version)"
  [[ "$v" == "$TARGET_VERSION" ]] || fail "E: B runs $v, not $TARGET_VERSION"
  signin_typed B "E install+email" || { stop; return 1; }
  local names; names="$(agents_here "$H_B")"
  [[ "$names" == "$FOLDER-2 " ]] && pass "E: the agent took the next free name \"$FOLDER-2\" with no question" \
    || fail "E: agent key files on B: \"$names\" (wanted \"$FOLDER-2\")"
  stop
  local out; out="$(ds B status --all 2>&1)"; say "E: datastash status --all on B:"; sed 's/^/    | /' <<<"$out" | head -n 20
  grep -qF "$FOLDER-2" <<<"$out" && grep -F "$FOLDER" <<<"$out" | grep -qvF "$FOLDER-2" \
    && pass "E: B's status list shows both computers' agents" || fail "E: B's status list does not show both agents"
}

cleanup_agents() {  # cleanup_agents <id> <label>: the person's typed uninstall of all, so the test account has no agents
  local id="$1" label="${2:-Z}"; STEP=Z
  say "===== $label: /datastash:uninstall all from computer $id"
  start "$id" || return 1
  idle; type_line "/datastash:uninstall all"
  if wait_until 'pane | grep -qE "type exactly: \"?remove all [0-9]+"' 90; then
    local m; m="$(pane | tr -s ' \t\n' ' ' | grep -oE 'remove all [0-9]+' | tail -n 1)"; idle; type_line "$m"
    wait_until 'pane | grep -qiE "uninstalled|removed [0-9]"' 120 && say "$label: \"$m\" done" || say "$label: no uninstall line seen"
    idle; say "$label: what the person sees:"; after_typed "$m"
  else say "$label: no agents listed"; show_tail; fi
  CLEANED=1
  # the account-wide check: the same typed uninstall again lists no agent at all (its list is the whole account's)
  idle; local c0; c0="$(seen "remove all")"
  type_line "/datastash:uninstall all"; sleep 5; idle
  say "$label: /datastash:uninstall all again:"; after_typed "/datastash:uninstall all" | tail -n 6
  if [[ "$(seen "remove all")" -gt "$c0" ]]; then fail "$label: agents are left on the test account"; else pass "$label: the test account has no agents (the account-wide list was removed; a second uninstall all finds nothing)"; fi
  stop
}

say "===== e2e-real (XLI-487): plugin $TARGET_VERSION against https://getdatastash.com"
START_S=$(date +%s)
step_C
step_D
step_U
step_E
if [[ -n "$SIGNED" ]]; then cleanup_agents "${SIGNED##* }" Z || true; else say "Z: no computer of this run signed in, so it made no agent"; CLEANED=1; fi

say "===== summary ($(( ($(date +%s) - START_S) / 60 )) min)"
printf '  %s\n' "${RESULTS[@]}"
FIRST="$(printf '%s\n' "${RESULTS[@]}" | grep -m 1 '^FAIL' | sed 's/^FAIL  //')"
if ((FAILS)); then say "RESULT: FAIL ($FAILS failed, $(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') passed); first failure: $FIRST"; exit 1; fi
say "RESULT: PASS ($(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') checks), plugin $TARGET_VERSION"
