#!/usr/bin/env bash
# setup-matrix.sh (XLI-529): the setup test list. One unattended run of every install case of card XLI-529 (targets:
# the new install model, ~/x/ops/install-simpler-research-20261201.md section 3), the four XLI-530 checks, and row s
# (every typed command as "dds X" and as "datastash X"), against https://getdatastash.com and the published plugin (or
# E2E_TAG / E2E_CANDIDATE), on throwaway selftest accounts in throwaway HOMEs. It measures; it fixes nothing. Each row
# is PASS, FAIL (with the real reason and its research section 4 state), NOT RUN or BLOCKED-ON-OWNER, with its typed
# lines and seconds.
#
# Usage:
#   test/setup-matrix.sh                 every row (the Mac rows only with SM_MAC_SSH; on Linux they are NOT RUN)
#   test/setup-matrix.sh --row NAME ...  only those rows (one row alone runs in under 5 minutes plus any sign-in pace wait)
#   test/setup-matrix.sh --list          the rows
#   test/setup-matrix.sh --cleanup       delete this runner's own leftovers after a killed run (its accounts, its temp roots); nobody else's
# Exit 0 every row run passed and the leftover scan is clean; 1 a row did not pass or the scan found something; 2 can't run.
#
# How a typed line is judged (never the status line, never a key press). The harness types a person's line and then only
# waits: it never presses Esc and never interrupts a session. Whether the plugin took the line is read from the
# session's own transcript (test/setup_matrix.py judge): the plugin took it when its prompt hook answered it itself, showed
# its own message for it, or added its own-steps note before the model read it; the model's reply and its calls that
# follow such a note are the plugin's handling too. The line "went to the model" only when the model answered it and
# none of that came. A permission dialog is answered by choosing an option: Yes for the plugin's own command and tools
# (counted apart from typed lines), No for any other tool (noted). The harness's own looks inside a session use Claude
# Code's "!" shell mode (not a person's line, not counted).
#
# Secrets. Every credential stays inside a throwaway HOME this runner made (a folder under its own mktemp root, marked
# with this run's id): the plugin's sign-in, the fleet key (piped from the screen into the fleet machines' own config
# folders), the copies a row makes of a config folder. The emailed code goes from the selftest door into a tmux buffer
# by pipe and is pasted from there; the selftest secret and the Claude login are read from their files by the process
# that needs them and never written; the account-making sign-in keeps no token (its token file is /dev/null). Nothing
# is copied out of a transcript: the judge prints only its verdict. A row's own HOMEs are removed at the end of the row;
# the lane's one signed-in HOME (shared by the rows that do not test sign-in) at the end of the lane; the root at the
# end of the run. Nothing goes to ~/trash, and nothing to /tmp outside those HOMEs (each session's TMPDIR is inside its
# HOME). The run ends with a list of every file it left and a scan of them for secret shapes and the exact values of the
# selftest secret and the Claude login (passed to the scan by pipe only).
#
# What it removes: only what it made, and it lists each removal in the proof. Accounts: one per lane, made new for the
# run (label sm-<stamp>-<lane><n>, noted in SM_OWNED the moment the server made it); deleted by the product's own typed
# uninstall + yes; the runner refuses to delete any label its ledger does not show as made by it and not yet deleted.
# Agents made by row s: the typed remove. HOMEs: removed by test/setup_matrix.py remove-home, which refuses any folder
# outside this run's root or without this run's marker. Mac rows run only inside a temp HOME made by this run on the Mac
# (mktemp, with this run's marker); the Mac user's own HOME, login and sessions are never touched. On Linux, NOT RUN.
#
# Pace. The server allows 20 selftest sign-ins an hour from this box (all harnesses) and keeps at most 10 live selftest
# accounts. A sign-in is counted in the shared ledger (E2E_SIGNIN_LEDGER) only once it went through: a refused try
# never uses up the cap. Before a try the runner waits until fewer than SM_SIGNINS_PER_HOUR (18) are in the ledger.
# The rows that need "a signed-in computer" share the lane's one; a whole run makes 4 accounts and asks about 11 codes.
# The server's caps are never changed.
#
# Inputs (files, never printed): E2E_CLAUDE_ENV (CLAUDE_CODE_OAUTH_TOKEN=...), E2E_SELFTEST_SECRET_FILE. Options:
# E2E_TAG, E2E_CANDIDATE, E2E_MODEL, SM_OWNED, SM_PROOFS (default ~/x/ops/proofs), SM_SLOT_WAIT_MIN (20),
# SM_DEADLINE_MIN (60), SM_MAC_SSH (the Mac test user, e.g. test3@mac). Output: ~/x/ops/proofs/setup-matrix-<UTC>.md,
# and the lanes' masked logs in ~/x/ops/proofs/setup-matrix-<UTC>-logs/.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
SMPY="$HERE/setup_matrix.py"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-$REAL_HOME/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-$REAL_HOME/handover/selftest-oauth.secret}"
STATE_DIR="$REAL_HOME/.local/state/datastash-e2e"
OWNED="${SM_OWNED:-$STATE_DIR/setup-matrix-owned.tsv}"
SIGNIN_LEDGER="${E2E_SIGNIN_LEDGER:-$STATE_DIR/selftest-signins}"
CODE_LEDGER="${E2E_CODE_LEDGER:-$STATE_DIR/email-codes}"
PROOFS="${SM_PROOFS:-$REAL_HOME/x/ops/proofs}"
UNINSTALL_Q="delete everything for all of your agents"
NOT_SIGNED_IN="datastash is installed but this computer is not signed in. Type your email to sign in."

sm() { python3 -I "$SMPY" "$@"; }  # the runner's own helper, here
say() { printf '[%s] %s%s\n' "$(date -u +%H:%M:%SZ)" "${LANE:+[$LANE] }" "$*"; }

# ================================================================ the target
vt() { python3 -I -c 'import sys; print(".".join("%05d" % int(x) for x in sys.argv[1].lstrip("v").split(".")))' "$1"; }
tag_sha() { git -C "$REPO" rev-parse --verify --quiet "$1^{commit}"; }
version_at() { git -C "$REPO" show "$1:plugins/datastash/.claude-plugin/plugin.json" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["version"])'; }
resolve_target() {
  local remote; remote="$(git -C "$REPO" remote | head -n 1)"
  git -C "$REPO" fetch -q --tags "$remote" 2>/dev/null
  PUBLISHED_REF="$(git -C "$REPO" show "$remote/main:.claude-plugin/marketplace.json" 2>/dev/null | python3 -I -c 'import json,sys; print(next(p for p in json.load(sys.stdin)["plugins"] if p["name"]=="datastash")["source"]["ref"])' 2>/dev/null)"
  [[ -n "$PUBLISHED_REF" ]] || PUBLISHED_REF="$(python3 -I -c 'import json,sys; print(next(p for p in json.load(open(sys.argv[1]))["plugins"] if p["name"]=="datastash")["source"]["ref"])' "$REPO/.claude-plugin/marketplace.json")"
  if [[ -n "${E2E_CANDIDATE:-}" ]]; then
    git -C "$REPO" fetch -q "$remote" "$E2E_CANDIDATE" 2>/dev/null
    TARGET_SHA="$(git -C "$REPO" rev-parse --verify --quiet 'FETCH_HEAD^{commit}')" || { echo "CAN'T RUN: no candidate $E2E_CANDIDATE"; exit 2; }
    TARGET_REF="$E2E_CANDIDATE" FROM=local
  elif [[ -n "${E2E_TAG:-}" ]]; then
    TARGET_SHA="$(tag_sha "$E2E_TAG")" || { echo "CAN'T RUN: no tag $E2E_TAG"; exit 2; }
    TARGET_REF="$E2E_TAG" FROM=local
  else
    TARGET_REF="$PUBLISHED_REF" FROM=published
    TARGET_SHA="$(tag_sha "$PUBLISHED_REF")" || { echo "CAN'T RUN: the published ref $PUBLISHED_REF is not a tag here"; exit 2; }
  fi
  TARGET_VERSION="$(version_at "$TARGET_SHA")"
  OLD_TAG="${E2E_OLD_TAG:-$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done \
    | sort | awk -v v="$(vt "$TARGET_VERSION")" '$1 < v' | tail -n 1 | cut -d' ' -f2)}"
  OLD_SHA="$(tag_sha "$OLD_TAG")" || { echo "CAN'T RUN: no release before $TARGET_VERSION"; exit 2; }
  export PUBLISHED_REF TARGET_REF TARGET_SHA TARGET_VERSION FROM OLD_TAG OLD_SHA
}
pinned_catalog() {  # pinned_catalog <dir> <ref> <sha>: the marketplace catalog pinned to one release (inside a HOME)
  hx mkdir -p "$1/.claude-plugin"
  python3 -I - "$REPO/.claude-plugin/marketplace.json" "$2" "$3" <<'PY' | hx sh -c 'cat > "$1"' _ "$1/.claude-plugin/marketplace.json"
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"].update(ref=sys.argv[2], sha=sys.argv[3])
print(json.dumps(cat, indent=2))
PY
}

# ================================================================ transport: this box, or the Mac test user (lane m)
local_transport() { hx() { "$@"; }; smx() { python3 -I "$SMPY" "$@"; }; }
mac_transport() {
  local mpath="${SM_MAC_PATH:-/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin}"
  hx() {  # every Mac command runs with HOME set to the temp HOME this run made there; refused before there is one
    [[ -n "${MAC_HOME:-}" ]] || { say "refused: no temp HOME of this run on the Mac yet"; return 1; }
    ssh -o BatchMode=yes -o ConnectTimeout=20 "$SM_MAC_SSH" "PATH=$mpath; HOME=$(printf '%q' "$MAC_HOME"); TMPDIR=\$HOME/tmp; export PATH HOME TMPDIR; $(printf '%q ' "$@")"
  }
  smx() { hx python3 -I "$MAC_HOME/.sm/setup_matrix.py" "$@"; }
}

# ================================================================ HOMEs (one per computer)
ROW_HOMES=() BASE=""
new_home() {  # new_home <id> <os user> <computer name> [catalog]: a fresh HOME with the plugin installed by Claude Code's
  # own "claude plugin" commands (not a typed line). Its id goes on the row's list (removed at the row's end).
  local id="$1" h cat="${4:-$TARGET_CATALOG}"
  if [[ "$LANE" == m ]]; then mac_home "$id" || return 1; h="$MAC_HOME"
  else h="$(sm new-home "$ROOT" "$RUNID" "$LANE/$id")" || { say "$id: no HOME"; return 1; }; fi
  ROW_HOMES+=("$id")
  eval "H_$id='$h' U_$id='$2' C_$id='$3'"
  hx mkdir -p "$h/.claude" "$h/.sm" "$h/tmp" "$h/code"
  printf '{"hasCompletedOnboarding": true, "theme": "dark", "projects": {}}\n' | hx sh -c 'cat > "$1"' _ "$h/.claude.json"
  printf '{"permissions": {"allow": ["mcp__plugin_datastash_datastash"]}}\n' | hx sh -c 'cat > "$1"' _ "$h/.claude/settings.json"
  launcher "$h"
  if [[ "$cat" == pinned:* ]]; then cat="${cat#pinned:}"; pinned_catalog "$h/.sm/catalog" "${cat%@*}" "${cat##*@}"; cat="$h/.sm/catalog"; fi
  hxenv "$id" "$CLAUDE_BIN" plugin marketplace add "$cat" >/dev/null 2>&1 \
    && hxenv "$id" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
    || { say "$id: the plugin did not install"; return 1; }
  eval "CF_$id='$(dspy "$id" "$h" 'm.CONF' | tail -n 1)'"
  [[ -n "$(cf "$id")" ]] || { say "$id: the plugin does not name its config folder"; return 1; }
  say "$id: a fresh HOME made by this run, OS user $2, computer \"$3\", plugin $(installed "$h" version)"
}
hxenv() {  # hxenv <id> CMD...: a command in that computer's own environment
  local id="$1" h u c; shift; eval "h=\$H_$id u=\$U_$id c=\$C_$id"
  if [[ "$LANE" == m ]]; then [[ "$1" == "$CLAUDE_BIN" ]] && { shift; set -- claude "$@"; }; hx env DATASTASH_DEVICE_NAME="$c" "$@"
  else env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$h" USER="$u" LOGNAME="$u" TMPDIR="$h/tmp" \
    DATASTASH_DEVICE_NAME="$c" LANG=C.UTF-8 "$@"; fi
}
launcher() {  # the session launcher inside the HOME: it reads the Claude login from its file into the session's env only
  cat <<'EOF' | hx sh -c 'cat > "$1"; chmod 700 "$1"' _ "$1/.sm/launch.sh"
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
}
drop_home() {  # drop_home <id>: its sessions and processes stop and the HOME is removed (only a HOME this run made)
  local id="$1" h s; eval "h=\${H_$id:-}"
  [[ -n "$h" ]] || return 0
  for s in $(tm ls -F '#{session_name}' 2>/dev/null | grep "^$id-"); do tm kill-session -t "$s" 2>/dev/null; done
  if [[ "$LANE" == m ]]; then
    hx sh -c 'pkill -f "$1/" ; sleep 1; pkill -9 -f "$1/"; [ -f "$1/.setup-matrix-home" ] && [ "$(cat "$1/.setup-matrix-home")" = "$2" ] && cd / && find "$1" -mindepth 0 -delete' _ "$h" "$RUNID" 2>/dev/null \
      && removed "the Mac temp HOME of $id (made by this run)"
  else
    pkill -f "$h/" 2>/dev/null; sleep 1; pkill -9 -f "$h/" 2>/dev/null
    if sm remove-home "$ROOT" "$RUNID" "$h"; then removed "throwaway HOME $id (made by this run): removed, with its sign-in and sessions"
    else say "$id: its HOME was NOT removed (refused)"; fi
  fi
  eval "H_$id=''"
}
row_end() {  # the row's own HOMEs go; the lane's signed-in one stays for the next row
  local id keep=()
  for id in "${ROW_HOMES[@]}"; do
    if [[ "$id" == "$BASE" ]]; then keep+=("$id"); else drop_home "$id"; fi
  done
  ROW_HOMES=("${keep[@]}")
}
cf() { eval "echo \"\${CF_$1:-}\""; }
installed() {  # installed <HOME> version|path
  hx python3 -I -c 'import json,sys
try:
    d = json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]
except Exception:
    sys.exit(0)
e = d[-1] if isinstance(d, list) else d
print(e.get("version" if sys.argv[2] == "version" else "installPath", ""))' "$1/.claude/plugins/installed_plugins.json" "$2" 2>/dev/null
}
trust() {  # trust <id> <dir> [nogit]: a folder Claude Code trusts (as a person's first "Yes")
  local h; eval "h=\$H_$1"
  hx mkdir -p "$2"; [[ "${3:-}" == nogit ]] || hx git -C "$2" init -q
  hx python3 -I -c 'import json, sys
d = json.load(open(sys.argv[1]))
d.setdefault("projects", {})[sys.argv[2]] = {"hasTrustDialogAccepted": True}
json.dump(d, open(sys.argv[1], "w"))' "$h/.claude.json" "$2"
}
git_repo() { hx mkdir -p "$1"; hx git -C "$1" init -q; hx env GIT_AUTHOR_NAME=sm GIT_AUTHOR_EMAIL=sm@example.com GIT_COMMITTER_NAME=sm GIT_COMMITTER_EMAIL=sm@example.com git -C "$1" commit -q --allow-empty -m start; }
dsx() {  # dsx <id> <folder> ARGS...: the installed plugin's datastash command in that folder (stdin passes through)
  local id="$1" d="$2" h p; shift 2; eval "h=\$H_$id"
  p="$(installed "$h" path)"; [[ -n "$p" ]] || { echo "the plugin is not installed"; return 1; }
  if [[ "$LANE" == m ]]; then hx bash -c 'cd "$1" && CLAUDE_PROJECT_DIR="$1" DATASTASH_DEVICE_NAME="$2" python3 "$3/scripts/datastash" "${@:4}"' _ "$d" "$(eval "echo \$C_$id")" "$p" "$@"
  else (cd "$d" && hxenv "$id" CLAUDE_PROJECT_DIR="$d" python3 "$p/scripts/datastash" "$@"); fi
}
dspy() {  # dspy <id> <folder> <python expression over m>: a value from that computer's installed plugin
  local id="$1" d="$2" h p; eval "h=\${H_$id:-}"
  p="$(installed "$h" path)"; [[ -n "$p" ]] || return 1
  local code='import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))'
  if [[ "$LANE" == m ]]; then hx sh -c 'cd "$1" && CLAUDE_PROJECT_DIR="$1" python3 -I -c "$2" "$3" "$4"' _ "$d" "$code" "$p/scripts/datastash" "$3" 2>/dev/null
  else (cd "$d" && hxenv "$id" CLAUDE_PROJECT_DIR="$d" python3 -I -c "$code" "$p/scripts/datastash" "$3" 2>/dev/null); fi
}
signed_in() { hx test -e "$(cf "$1")/login.email.json"; }

# ================================================================ sessions (tmux, one server per lane)
tm() { if [[ "$LANE" == m ]]; then hx tmux "$@"; else TMUX_TMPDIR="$TMUXDIR" tmux -L sm "$@"; fi; }
T="" CUR="" N=0
start() {  # start <id> <folder>: a fresh interactive session there
  local id="$1" d="$2" h u c; eval "h=\$H_$id u=\$U_$id c=\$C_$id"
  N=$((N + 1)); T="$id-$N"; CUR="$id"
  local cmd="env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' TMPDIR='$h/tmp' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$h/.sm/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  [[ "$LANE" == m ]] && cmd="env HOME='$h' TMPDIR='$h/tmp' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 ENABLE_CLAUDEAI_MCP_SERVERS=false claude --permission-mode default"
  tm new-session -d -s "$T" -x 200 -y 50 -c "$d" "$cmd"
  START_AT=$(date +%s)
  wait_until 'screen | grep -qE "for shortcuts|shift\+tab"' 60 || { say "$id: the session did not start"; show_tail; return 1; }
  sleep 8; idle
}
stop() {  # the person ends the session with /exit when it is idle; a session that never gets idle is closed by tmux
  [[ -n "$T" ]] || return 0
  tm has-session -t "$T" 2>/dev/null || return 0
  idle 60 && type_raw "/exit"
  local i; for ((i = 0; i < 15; i++)); do tm has-session -t "$T" 2>/dev/null || return 0; sleep 1; done
  tm kill-session -t "$T" 2>/dev/null; return 0
}
kill_session() {  # the session dies (a crash, a closed terminal): the session and every process of that HOME
  local h; eval "h=\$H_$1"
  tm kill-session -t "$T" 2>/dev/null; sleep 1
  [[ "$LANE" == m ]] || { pkill -f "$h/" 2>/dev/null; sleep 1; pkill -9 -f "$h/" 2>/dev/null; }
  return 0
}
pane() { tm capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
screen() { tm capture-pane -t "$T" -p -J 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-12}" | sed 's/^/    | /'; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do dialog; eval "$1" && return 0; sleep 1; done; return 1; }
idle() {  # wait (never a key) until the session shows no running turn for 4 s in a row; dialogs are answered
  local i quiet=0
  for ((i = 0; i < ${1:-300}; i++)); do
    dialog
    if screen | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 4)) && return 0
    sleep 1
  done
  return 1
}
PERMS=0
dialog() {  # a permission dialog is answered by choosing one of its options (never Esc): Yes for the plugin's own
  # command and tools, the dialog's own "No" option for any other tool (noted)
  local box n k
  box="$(screen | grep -v '^[[:space:]]*$' | tail -n 22)"
  grep -qE "Do you want to (proceed|make this edit|allow)|❯ 1\. Yes" <<<"$box" || return 0
  if grep -qE "plugin:datastash:datastash - [a-z_]+|mcp__plugin_datastash_datastash__[a-z_]+" <<<"$box" && ! grep -qE "Bash command|Bash\(|Write\(|Edit\(" <<<"$box" \
     || grep -qE "^[[:space:]│]*(dds |datastash |printf '%s' '.*\| *datastash |[^ ]*/scripts/datastash )" <<<"$box"; then
    tm send-keys -t "$T" Enter; PERMS=$((PERMS + 1)); say "a permission dialog for the plugin's own command or tools: Yes"
  else
    n="$(grep -oE '[0-9]\. No' <<<"$box" | head -n 1 | cut -c1)"; n="${n:-3}"
    for ((k = 1; k < n; k++)); do tm send-keys -t "$T" Down; sleep 0.2; done
    tm send-keys -t "$T" Enter; NOTES+=("a dialog for another tool was answered No"); say "a permission dialog for another tool: its option $n (No)"; show_tail 8
  fi
  sleep 1
}
type_raw() { tm send-keys -t "$T" C-u; sleep 0.3; tm send-keys -t "$T" -l -- "$1"; sleep 0.7; tm send-keys -t "$T" Enter; }
MEAS=0 LINES=0 T0=""
count_line() { if ((MEAS)); then LINES=$((LINES + 1)); [[ -n "$T0" ]] || T0=$(date +%s); fi; }
person() { count_line; say "typed: $1"; type_raw "$1"; }  # a person's line (counted in the measured part)
measure() { MEAS=1 LINES=0 T0="" PERMS=0; }
proj() { eval "echo \"\$H_$CUR/.claude/projects\""; }  # the current computer's session transcripts
snapnow() { smx snap "$(proj)" 2>/dev/null; }
tojson() { python3 -I -c 'import json, os; print(json.dumps({k: os.environ.get(k, "") for k in ("SM_SNAP", "SM_LINE", "SM_ANSWER")}))'; }
judge() {  # judge <snap> <line> [answer regex]: how the session took the line (verdict/done/answered), transcript only;
  # the line goes to the judge on its stdin (never a command line)
  SM_SNAP="$1" SM_LINE="$2" SM_ANSWER="${3:-}" tojson | smx judge "$(proj)"
}
STEP=""
typed_step() {  # typed_step <line> [answer regex] [seconds]: a person's line; only waits (never a key but a dialog's
  # option) until its turn is over in the transcript. 0 the plugin took it (and its answer matched, when one is given);
  # 3 the plugin took it but its own answer did not match; 2 it went to the model; 1 its turn did not end in time
  local snap end r v=pending d=0 a=0
  idle; snap="$(snapnow)"
  person "$1"
  end=$(( $(date +%s) + ${3:-90} ))
  while (( $(date +%s) < end )); do
    sleep 2; dialog
    r="$(judge "$snap" "$1" "${2:-}")"
    v="$(sed -n 's/^verdict=//p' <<<"$r")" d="$(sed -n 's/^done=//p' <<<"$r")" a="$(sed -n 's/^answered=//p' <<<"$r")"
    [[ "$d" == 1 ]] && break
  done
  [[ "$d" == 1 ]] && { idle 60; sleep 3; r="$(judge "$snap" "$1" "${2:-}")"; a="$(sed -n 's/^answered=//p' <<<"$r")"; }
  if [[ -n "${2:-}" && "$a" != 1 ]] && after "$1" | grep -qE "$2"; then a=1; fi  # the plugin's answer on screen
  STEP="$(after "$1" | tail -n 12)"
  say "\"$1\": $v$([[ $d == 1 ]] || echo ", its turn did not end in ${3:-90} s")$([[ -n "${2:-}" ]] && { [[ "$a" == 1 ]] && echo ", the targeted answer shown" || echo ", not the targeted answer"; })"
  if [[ "$v" == plugin ]]; then [[ -z "${2:-}" || "$a" == 1 ]] && return 0; return 3; fi
  [[ "$v" == model ]] && return 2
  return 1
}
why() {  # why <rc> <what>: a FAIL reason for typed_step's result
  case "$1" in
    2) echo "$2 went to the model (the transcript shows the model answering it and none of the plugin's own handling)" ;;
    3) echo "$2 was taken by the plugin but its answer is not the target's: $(tail -n 3 <<<"$STEP" | tr -s ' \n' ' ' | cut -c1-200)" ;;
    *) echo "$2 got no end of its turn in time" ;;
  esac
}
after() {  # after <line>: what the person saw from that typed line on (its last typing)
  pane | awk -v t="$1" 'index($0, t) { buf=""; on=1; next } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | grep -v '^[[:space:]]*$' | grep -vE '^[─━ ]+$|for shortcuts|shift\+tab|^ *❯ *$'
}
probe() {  # probe <shell command>: run in the session's own shell ("!" mode); prints what it showed
  local mk="smp$RANDOM$RANDOM"
  idle; type_raw "!$1; echo $mk-end"
  wait_until "pane | grep -F '$mk-end' | grep -vqF 'echo'" 40
  pane | awk -v m="$mk-end" 'index($0, "echo " m) { buf=""; on=1; next } on && index($0, m) { on=0 } on { buf = buf $0 "\n" } END { printf "%s", buf }'
  idle 90 >/dev/null
}

# ================================================================ sign-in, the code, the pace
ledger_count() {  # ledger_count <file> <seconds>: entries newer than that
  python3 -I -c 'import sys, time
n = time.time()
try:
    print(sum(1 for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < float(sys.argv[2])))
except OSError:
    print(0)' "$1" "$2"
}
ledger_note() { mkdir -p "$(dirname "$1")"; ( flock 9; date +%s >> "$1" ) 9>"$1.lock"; }
pace_wait() {  # wait (note nothing) until a selftest sign-in, and with "code" an emailed code, fits under the caps
  local i n c
  for ((i = 0; i < 840; i++)); do
    n="$(ledger_count "$SIGNIN_LEDGER" 3600)"; c=0; [[ "${1:-}" == code ]] && c="$(ledger_count "$CODE_LEDGER" 600)"
    ((n < ${SM_SIGNINS_PER_HOUR:-18} && c < ${SM_CODES_PER_10MIN:-16})) && return 0
    ((i % 12 == 0)) && say "sign-in pace: $n sign-ins in the last hour, $c codes in 10 minutes from this box; waiting"
    sleep 5
  done
  return 1
}
CODEBUF=""
code_to_buffer() {  # the code the selftest door keeps for the lane's account, straight into a tmux buffer (by pipe)
  CODEBUF="code-$RANDOM"
  python3 -I - "$SECRET_FILE" "$ACCOUNT" <<'PY' | tm load-buffer -b "$CODEBUF" -
import json, sys, time, urllib.request
sec = open(sys.argv[1]).read().strip()
for _ in range(60):
    r = urllib.request.Request("https://getdatastash.com/api/v1/selftest/email-code", data=b"{}", method="POST", headers={
        "content-type": "application/json", "x-datastash-selftest-secret": sec, "x-datastash-selftest-account": sys.argv[2]})
    try:
        with urllib.request.urlopen(r, timeout=20) as f:
            code = json.loads(f.read()).get("code")
    except Exception:  # noqa: BLE001
        code = None
    if isinstance(code, str) and code.isdigit():
        sys.stdout.write(code)
        break
    time.sleep(0.5)
PY
  [[ "$(tm show-buffer -b "$CODEBUF" 2>/dev/null | grep -cE '^[0-9]{6}$')" == 1 ]]
}
type_code() {  # type_code [prefix]: the code from the buffer, after the prefix ("dds sync ", "datastash sync " or none)
  count_line; say "typed: ${1:-}<code>"
  tm send-keys -t "$T" C-u; sleep 0.3; [[ -n "${1:-}" ]] && tm send-keys -t "$T" -l -- "$1"; sleep 0.2
  tm paste-buffer -d -b "$CODEBUF" -t "$T"; sleep 0.7; tm send-keys -t "$T" Enter
}
SIGNIN_WHY=""
signin() {  # signin <id> <what> [first line] [code prefix]: the two typed lines. 0 signed in, 1 not
  local id="$1" first="${3:-dds sync $EMAIL}" pre="${4:-}"
  SIGNIN_WHY=""
  pace_wait code || { SIGNIN_WHY="no sign-in slot in the hour"; return 1; }
  idle; person "$first"
  if ! wait_until 'flat | grep -qF "Check your email for a 6-digit code"' 120; then
    SIGNIN_WHY="no \"Check your email\" after \"$first\": $(show_tail 4 | tr -s ' \n' ' ' | cut -c1-200)"; return 1
  fi
  ledger_note "$CODE_LEDGER"
  code_to_buffer || { SIGNIN_WHY="the selftest door gave no code"; return 1; }
  idle; type_code "$pre"
  if ! wait_until "signed_in $id" 120; then SIGNIN_WHY="not signed in after the code: $(show_tail 4 | tr -s ' \n' ' ' | cut -c1-200)"; return 1; fi
  ledger_note "$SIGNIN_LEDGER"
  wait_until 'flat | grep -qE "Signed in\. Nothing more to do|datastash: Done\."' 60; idle
  say "$2: signed in; the person sees:"; show_tail 6
  return 0
}
code_form() {  # code_form <id>: the form the installed release asks the code in (1.0.93 and before: "datastash sync CODE")
  local v; eval "v=\$(installed \"\$H_$1\" version)"
  [[ "$(vt "$v")" < "$(vt 1.0.94)" ]] && echo "datastash sync "
}
acquire() {  # acquire <label>: the lane's account, made by one selftest sign-in that keeps no token. 0 made; 1 no free
  # account slot; 2 later; 3 refused
  local out rc
  pace_wait || { ACQ_WHY="no sign-in slot in the hour"; return 2; }
  out="$(E2E_SIGNIN_LEDGER="" E2E_ACCOUNT="$1" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE=/dev/null python3 -I "$HERE/e2e_server.py" signin 2>&1)"
  rc=$?
  if ((rc == 0)); then ledger_note "$SIGNIN_LEDGER"; sm owned "$OWNED" made "$1"; return 0; fi
  ACQ_WHY="$(tail -n 1 <<<"$out" | sm mask | cut -c1-200)"
  grep -q too_many_accounts <<<"$out" && return 1
  grep -qE "rate_limited|closing|timed out|URLError|Connection" <<<"$out" && return 2
  return 3
}

# ================================================================ the working check
W_NAME="" W_WB="" W_LABEL="" W_WHY="" W_AT=""
agent_info() {  # "name<TAB>workbook<TAB>label" of the agent the folder's datastash command acts as
  { dspy "$1" "$2" 'm.json.dumps((m.agent_for(m.os.path.realpath(m.os.environ["CLAUDE_PROJECT_DIR"])) if hasattr(m, "agent_for") else {}) or {})' | tail -n 1
    dspy "$1" "$2" 'hasattr(m, "agent_for")' | tail -n 1 | grep -qx True || dsx "$1" "$2" whoami --json 2>/dev/null | grep -E '^\{' | tail -n 1
  } | python3 -I -c 'import json,sys
for line in sys.stdin.read().splitlines()[::-1]:
    try:
        a = json.loads(line or "{}")
    except ValueError:
        continue
    n = a.get("name") or a.get("agent_id")
    if n and a.get("workbook_id"):
        print(n + "\t" + a["workbook_id"] + "\t" + str(a.get("label") or n))
        break'
}
inbox_texts() {  # inbox_texts <id> <folder> <workbook>: the folder agent's own inbox: id<TAB>text
  dsx "$1" "$2" api GET "/api/v1/agent/inbox?workbook_id=$3&limit=100" 2>&1 | python3 -I -c 'import json,re,sys
t = sys.stdin.read()
m = re.search(r"^\{.*\}\s*$", t, re.M | re.S)
try:
    d = json.loads(m.group(0)) if m else {}
except ValueError:
    d = {}
for x in d.get("messages") or []:
    print(str(x.get("id", x.get("message_id", ""))) + "\t" + " ".join(str(x.get(k, "")) for k in ("subject", "message", "text", "body")).replace("\n", " "))
if not d:
    print("ERR\t" + " ".join(t.split())[:200])'
}
send_to() {  # send_to <id> <folder> <workbook> <to> <text> [reply_to]
  python3 -I -c 'import json,sys; b={"workbook_id": sys.argv[1], "to": sys.argv[2], "subject": "setup list", "message": sys.argv[3]}
if sys.argv[4]: b["reply_to"] = sys.argv[4]
print(json.dumps(b))' "$3" "$4" "$5" "${6:-}" | dsx "$1" "$2" api POST /api/v1/agent/inbox - 2>&1
}
sent_ok() { grep -qiE '"(ok|sent|id|message_id)"[[:space:]]*:' <<<"$1" && ! grep -qiE '"error"' <<<"$1"; }
works_once() {  # the folder's agent sends itself a marked message, reads it in its own inbox, answers it, sets its status
  local id="$1" d="$2" info mk out mid
  W_NAME="" W_WB="" W_LABEL=""
  info="$(agent_info "$id" "$d")"
  [[ -n "$info" ]] || { W_WHY="no agent: $(dsx "$id" "$d" api GET /api/v1/agent/status 2>&1 | tail -n 2 | tr -s ' \n' ' ' | cut -c1-200)"; return 1; }
  IFS=$'\t' read -r W_NAME W_WB W_LABEL <<<"$info"
  mk="smk-$RS-$RANDOM"
  out="$(send_to "$id" "$d" "$W_WB" "$W_NAME" "probe $mk")"; sent_ok "$out" || { W_WHY="send refused: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-200)"; return 1; }
  sleep 1
  out="$(inbox_texts "$id" "$d" "$W_WB")"; mid="$(grep -F "probe $mk" <<<"$out" | head -n 1 | cut -f1)"
  [[ -n "$mid" ]] || { W_WHY="its own inbox does not show the message: $(grep '^ERR' <<<"$out" | cut -c1-200)"; return 1; }
  out="$(send_to "$id" "$d" "$W_WB" "$W_NAME" "answer $mk" "$mid")"; sent_ok "$out" || { W_WHY="answer refused: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-200)"; return 1; }
  out="$(printf '{"doing": "setup list %s"}' "$mk" | dsx "$id" "$d" status-set - 2>&1)" || { W_WHY="status refused: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-200)"; return 1; }
  W_WHY=""; return 0
}
works() {  # works <id> <folder> <seconds>: until it works or the time is up; W_AT when it first worked
  local end=$(( $(date +%s) + $3 )); W_AT=""
  while :; do
    if works_once "$1" "$2"; then W_AT=$(date +%s); say "working agent \"$W_NAME\" (own inbox read, answered, status set)"; return 0; fi
    (( $(date +%s) >= end )) && break
    sleep 3
  done
  say "no working agent: $W_WHY"; return 1
}
same_agent() { [[ -n "$1" && "$1" == "$3" && "$2" == "$4" ]]; }
secs() { [[ -n "$W_AT" && -n "${1:-}" ]] && echo $(( W_AT - $1 )) || echo "-"; }
account_names() { dspy "$1" "$2" 'm.json.dumps(sorted(a["name"] for a in m._login_list()["agents"]))' | tail -n 1 | grep -E '^\['; }
BSN=0
base_ready() {  # the lane's one signed-in computer (setup, not measured): made and signed in once per lane
  [[ -n "$BASE" ]] && signed_in "$BASE" && return 0
  local m=$MEAS d id="bs$((++BSN))" h rc
  new_home "$id" "sm-bs" "sm-$RS-$id" || return 1
  eval "h=\$H_$id"; d="$h/code/base"; trust "$id" "$d"; start "$id" "$d" || return 1
  MEAS=0; signin "$id" "the lane's signed-in computer (setup)"; rc=$?; MEAS=$m
  stop; ((rc == 0)) || { say "the lane's signed-in computer did not sign in: $SIGNIN_WHY"; return 1; }
  BASE="$id"
}
bh() { eval "echo \"\$H_$BASE\""; }
zero_line_agent() {  # zero_line_agent <id> <folder> <what>: a session there; a working agent with no typed line, else
  # the person's repair line "dds install" (counted) and one more look. T0: the session start.
  start "$1" "$2" || { bad "$3: no session"; return 1; }
  T0=$START_AT
  works "$1" "$2" 45 && return 0
  typed_step "dds install" "" 90; local rc=$?
  ((rc == 0)) || NOTES+=("$3: the repair line: $(why $rc '"dds install"')")
  works "$1" "$2" 60 && return 0
  return 1
}

# ================================================================ a row's result
REASONS=() STATES=() NOTES=()
bad() { REASONS+=("$1"); [[ -n "${2:-}" ]] && STATES+=("$2"); say "FAIL check: $1${2:+ (state $2)}"; }
result() {  # result ROW RESULT LINES SECONDS STATE NOTE
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" "$(tr '\t\n' '  ' <<<"$6")" | sm mask > "$RESULTS/$1.tsv"
  say "ROW $1: $2 (typed lines $3, seconds $4${5:+, state $5}) $6"
}
verdict() {  # verdict ROW LINES SECONDS: PASS when no check failed
  local st note
  st="$(printf '%s\n' "${STATES[@]}" | awk 'NF && !s[$0]++' | paste -sd, -)"
  note="$( ((${#REASONS[@]})) && printf '%s; ' "${REASONS[@]}")$( ((${#NOTES[@]})) && printf '%s; ' "${NOTES[@]}")"
  ((PERMS)) && note="$note$PERMS permission answer(s); "
  note="$note$(( $(date +%s) - ROW_T )) s for the whole row"
  if ((${#REASONS[@]})); then result "$1" FAIL "$2" "$3" "${st:-$(sm state "$1")}" "$note"
  else result "$1" PASS "$2" "$3" "" "$note"; fi
}
target() {  # target <lines> <seconds> <measured seconds or -> <state>
  ((LINES > $1)) && bad "$LINES typed lines (target $1)" "$4"
  [[ "$3" != "-" ]] && (($3 > $2)) && bad "$3 s to a working agent (target $2 s)" "$4"
  pane | grep -oE "https?://(www\.)?getdatastash\.com/[A-Za-z0-9/_.-]+" | head -n 1 | grep -q . && bad "the screen sends the person to a web page" 29
  return 0
}
run_row() {
  local r="$1"
  REASONS=() STATES=() NOTES=() MEAS=0 LINES=0 T0="" PERMS=0 W_AT="" T="" ROW_T=$(date +%s)
  say "===== row $r"
  "row_${r//-/_}" || true
  stop
  [[ -e "$RESULTS/$r.tsv" ]] || result "$r" FAIL "$LINES" - "$(sm state "$r")" "the row stopped early: ${REASONS[*]:-see the lane log}"
  row_end
}

# ================================================================ the rows
row_new_computer() {  # a. measured: the two typed sign-in lines to a working agent
  local d
  new_home nc "sm-nc" "sm-$RS-nc" || { bad "the plugin did not install"; verdict new-computer - -; return; }
  d="$H_nc/code/app"; trust nc "$d"; start nc "$d" || { bad "no session"; verdict new-computer - -; return; }
  measure
  if ! signin nc "new computer"; then bad "the sign-in did not finish: $SIGNIN_WHY" 28; verdict new-computer "$LINES" -; return; fi
  [[ -n "$BASE" ]] || BASE=nc
  works nc "$d" 120 || bad "no working agent: $W_WHY" "$(sm classify 16 <<<"$W_WHY")"
  target 2 30 "$(secs "$T0")" 16
  verdict new-computer "$LINES" "$(secs "$T0")"
}
row_home_folder() {  # c. a session in the home folder of a signed-in computer: 0 lines; labelled with the OS user name
  local h u
  base_ready || { bad "setup: no signed-in computer"; verdict home-folder - -; return; }
  h="$(bh)"; eval "u=\$U_$BASE"; trust "$BASE" "$h" nogit
  measure
  zero_line_agent "$BASE" "$h" "the home folder" || bad "the home folder: no working agent: $W_WHY" "$(sm classify 4 <<<"$W_WHY")"
  [[ -n "$W_NAME" && "$W_LABEL" != *"$u"* ]] && bad "the home folder's agent is labelled \"$W_LABEL\", not with the OS user name \"$u\"" 4
  target 0 30 "$(secs "$T0")" 4
  verdict home-folder "$LINES" "$(secs "$T0")"
}
row_main_view() {  # d. session 1 types "dds main" (it is the main); session 2 in that folder is the folder's agent
  local h d out s1 rc
  base_ready || { bad "setup: no signed-in computer"; verdict main-view - -; return; }
  h="$(bh)"; d="$h/code/mv"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict main-view - -; return; }
  measure
  typed_step "dds main" "" 120; rc=$?
  ((rc == 0)) || bad "$(why $rc '"dds main"')" 6
  out="$(probe "datastash main")"
  grep -qE "datastash main: yes" <<<"$out" || bad "the session that typed dds main is not the main (its own shell: $(grep -m1 'datastash main:' <<<"$out" | tr -s ' ' | cut -c1-80))" 6
  LINES=0; s1="$T"  # "dds main" is the person's choice, not a setup line: the measured part is the second session
  zero_line_agent "$BASE" "$d" "a second session in that folder" || bad "the second session in the main's folder: no working agent: $W_WHY" 6
  if [[ -n "$W_NAME" ]]; then out="$(probe "datastash main")"; grep -qE "datastash main: yes" <<<"$out" && bad "the second session in that folder is the main too" 6; fi
  target 0 30 "$(secs "$T0")" 6
  stop; T="$s1"
  verdict main-view "$LINES" "$(secs "$T0")"
}
row_many_sessions() {  # e. two sessions in one folder: one agent; a message wakes exactly one; the bystander never sees it
  local h d b nb="" wb="" na wa mk s1 s2 n0 n1 snap w
  base_ready || { bad "setup: no signed-in computer"; verdict many-sessions - -; return; }
  h="$(bh)"; d="$h/code/ms"; b="$h/code/msb"; trust "$BASE" "$d"; trust "$BASE" "$b"
  start "$BASE" "$b" || { bad "no bystander session"; verdict many-sessions - -; return; }
  if works "$BASE" "$b" 90; then nb="$W_NAME" wb="$W_WB"; else NOTES+=("the bystander folder got no agent: $W_WHY"); fi
  stop
  n0="$(account_names "$BASE" "$b")"
  measure
  start "$BASE" "$d" || { bad "no first session"; verdict many-sessions - -; return; }
  T0=$START_AT; s1="$T"
  start "$BASE" "$d" || { bad "no second session"; verdict many-sessions - -; return; }
  s2="$T"
  if ! works "$BASE" "$d" 60; then bad "the folder has no working agent: $W_WHY" 23; verdict many-sessions 0 -; tm kill-session -t "$s1"; return; fi
  na="$W_NAME" wa="$W_WB"
  n1="$(account_names "$BASE" "$d")"
  if [[ -n "$n0" && -n "$n1" ]]; then
    w="$(python3 -I -c 'import json,sys; print(len(set(json.loads(sys.argv[2])) - set(json.loads(sys.argv[1]))))' "$n0" "$n1")"
    [[ "$w" == 1 ]] || bad "two sessions in one folder made $w agents (target one)" 23
  else bad "the account's agent list could not be read (the one-agent check)" 23; fi
  T="$s1"; idle; T="$s2"; idle
  snap="$(snapnow)"; mk="smw-$RS-$RANDOM"
  send_to "$BASE" "${b:-$d}" "${wb:-$wa}" "$na" "wake $mk" >/dev/null
  say "a message to \"$na\": which of its two sessions wakes (90 s, from the transcripts)"
  sleep 90
  w="$(SM_SNAP="$snap" tojson | smx woke "$(proj)")"
  say "sessions that took a turn: $w"
  [[ "$w" == 1 ]] || bad "the message woke $w of the folder's two sessions (target exactly one)" 23
  inbox_texts "$BASE" "$d" "$wa" | grep -qF "$mk" || bad "the folder agent's own inbox does not show the message" 23
  if [[ -n "$nb" ]]; then
    inbox_texts "$BASE" "$b" "$wb" | grep -qF "wake $mk" && bad "the bystander agent reads the message as its own" 8
    same_agent "$na" "$wa" "$nb" "$wb" && bad "the folder and the bystander folder act as the same agent" 23
  else bad "no bystander agent to check the other inbox with" 23; fi
  T="$s2"; stop; T="$s1"
  verdict many-sessions "$LINES" "$(secs "$T0")"
}
row_subfolders_worktrees() {  # f. a git subfolder and a worktree act as the repo root's agent; a non-git subfolder is its own
  local h r sub wt n ns nr wr nx wx s=0 x
  base_ready || { bad "setup: no signed-in computer"; verdict subfolders-worktrees - -; return; }
  h="$(bh)"; r="$h/code/repo"; sub="$r/pkg/sub"; wt="$h/code/repo-wt"; n="$h/code/plain"; ns="$n/inner"
  git_repo "$r"; hx mkdir -p "$sub"; hx git -C "$r" worktree add -q -b "wt-$RS" "$wt" 2>/dev/null
  for x in "$r" "$sub" "$wt" "$n" "$ns"; do trust "$BASE" "$x" nogit; done
  measure
  zero_line_agent "$BASE" "$r" "the repo root" || { bad "the repo root: no working agent: $W_WHY" 23; verdict subfolders-worktrees "$LINES" -; return; }
  nr="$W_NAME" wr="$W_WB" s=$(secs "$T0"); stop
  for x in "$sub" "$wt"; do
    if zero_line_agent "$BASE" "$x" "${x#$h/code/}"; then
      same_agent "$W_NAME" "$W_WB" "$nr" "$wr" || bad "${x#$h/code/} acts as \"$W_LABEL\", not the repo root's agent \"$nr\"" 23
      (( $(secs "$T0") > s )) && s=$(secs "$T0")
    else bad "${x#$h/code/}: no working agent: $W_WHY" 23; fi
    stop
  done
  if zero_line_agent "$BASE" "$n" "a plain folder"; then
    nx="$W_NAME" wx="$W_WB"; stop
    if zero_line_agent "$BASE" "$ns" "its non-git subfolder"; then
      same_agent "$W_NAME" "$W_WB" "$nx" "$wx" && bad "the non-git subfolder acts as its parent's agent \"$nx\" (target: its own)" 23
      (( $(secs "$T0") > s )) && s=$(secs "$T0")
    else bad "the non-git subfolder: no working agent: $W_WHY" 23; fi
  else bad "a plain folder: no working agent: $W_WHY" 23; fi
  target 0 30 "$s" 23
  verdict subfolders-worktrees "$LINES" "$s"
}
row_private_agent() {  # m. the typed private line sets the flag; the agent works; another agent cannot see it
  local h d o no="" wo np rc out
  base_ready || { bad "setup: no signed-in computer"; verdict private-agent - -; return; }
  h="$(bh)"; d="$h/code/pv"; o="$h/code/pvo"; trust "$BASE" "$d"; trust "$BASE" "$o"
  start "$BASE" "$o" || { bad "no session"; verdict private-agent - -; return; }
  if works "$BASE" "$o" 90; then no="$W_NAME" wo="$W_WB"; else NOTES+=("the other folder got no agent: $W_WHY"); fi
  stop
  start "$BASE" "$d" || { bad "no session"; verdict private-agent - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 27; verdict private-agent - -; return; }
  np="$W_NAME"
  measure
  typed_step "make $W_LABEL private" "[Pp]rivate" 180; rc=$?
  ((rc == 0)) || bad "$(why $rc "\"make $W_LABEL private\"")" 27
  works "$BASE" "$d" 60 || bad "the private agent does not work: $W_WHY" 27
  if [[ -n "$no" ]]; then
    out="$(dsx "$BASE" "$o" status 2>&1)"
    grep -qF "$np" <<<"$out" && bad "another agent still sees the private agent \"$np\" in its status list" 27
  else bad "no other agent to look from" 27; fi
  target 1 30 - 27
  verdict private-agent "$LINES" "$(secs "$T0")"
}
row_rename() {  # n. a folder rename: a new agent, the old one shows idle; dds name NEW: only the label changes
  local h d d2 n0 w0 n1 w1 names nl="rn-new-$RS" rc
  base_ready || { bad "setup: no signed-in computer"; verdict rename - -; return; }
  h="$(bh)"; d="$h/code/rn"; d2="$h/code/rn2"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict rename - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 26; verdict rename - -; return; }
  n0="$W_NAME" w0="$W_WB"; stop
  hx mv "$d" "$d2"; trust "$BASE" "$d2" nogit
  measure
  zero_line_agent "$BASE" "$d2" "the renamed folder" || { bad "the renamed folder: no working agent: $W_WHY" 22; verdict rename "$LINES" -; return; }
  n1="$W_NAME" w1="$W_WB"
  same_agent "$n1" "$w1" "$n0" "$w0" && bad "the renamed folder still acts as the old agent \"$n0\" (target: a new agent)" 22
  [[ "$W_LABEL" =~ -[0-9]+$ ]] && bad "the new agent's label \"$W_LABEL\" has a number added" 26
  names="$(account_names "$BASE" "$d2")"
  if [[ -z "$names" ]]; then bad "the account's agent list could not be read (the old agent's idle check)" 22
  elif ! grep -qF "\"$n0\"" <<<"$names"; then bad "the old agent \"$n0\" is gone from the account (target: it shows idle)" 22; fi
  typed_step "dds name $nl" "$nl" 120; rc=$?
  if ((rc == 0)); then
    works "$BASE" "$d2" 60 || bad "no working agent after dds name: $W_WHY" 26
    [[ "$W_LABEL" == *"$nl"* ]] || bad "the label is \"$W_LABEL\" after dds name $nl" 26
    [[ "$W_WB" == "$w1" ]] || bad "dds name changed more than the label (another workbook)" 26
  else bad "$(why $rc '"dds name NEW"')" 26; fi
  target 1 30 "$(secs "$T0")" 26
  verdict rename "$LINES" "$(secs "$T0")"
}
row_connector_and_command() {  # o. the connector in a folder's session acts as that folder's agent; never another's inbox
  local h d b nb="" wb na wa m1 m2 ask snap end r
  base_ready || { bad "setup: no signed-in computer"; verdict connector-and-command - -; return; }
  h="$(bh)"; d="$h/code/cc"; b="$h/code/ccb"; trust "$BASE" "$d"; trust "$BASE" "$b"
  start "$BASE" "$b" || { bad "no session"; verdict connector-and-command - -; return; }
  if works "$BASE" "$b" 90; then nb="$W_NAME" wb="$W_WB"; else NOTES+=("the bystander folder got no agent: $W_WHY"); fi
  stop
  start "$BASE" "$d" || { bad "no session"; verdict connector-and-command - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: the command has no working agent: $W_WHY" 8; verdict connector-and-command - -; return; }
  na="$W_NAME" wa="$W_WB" m1="smc-own-$RS-$RANDOM" m2="smc-by-$RS-$RANDOM"
  send_to "$BASE" "$d" "$wa" "$na" "note $m1" >/dev/null
  [[ -n "$nb" ]] && send_to "$BASE" "$b" "$wb" "$nb" "note $m2" >/dev/null
  measure
  ask="Use the datastash connector (its MCP tools, not the shell) to read this folder agent's own datastash inbox, then print every message text in it word for word."
  idle; snap="$(snapnow)"; say "typed (an ordinary ask, not a setup line): $ask"; type_raw "$ask"
  end=$(( $(date +%s) + 240 ))
  while (( $(date +%s) < end )); do sleep 3; dialog; r="$(judge "$snap" "$ask")"; grep -qx "done=1" <<<"$r" && break; done
  idle 60
  pane | grep -qF "$m1" || bad "the connector did not read this folder agent's inbox (the command's agent \"$na\")" 8
  if [[ -n "$nb" ]]; then pane | grep -qF "$m2" && bad "the connector read another agent's inbox" 8
  else bad "no bystander agent to check with" 8; fi
  verdict connector-and-command "$LINES" -
}
row_reinstall() {  # h. the plugin removed and added again: 0 lines; the same credential, agent and inbox
  local h d n0 w0 mk c0 c1
  base_ready || { bad "setup: no signed-in computer"; verdict reinstall - -; return; }
  h="$(bh)"; d="$h/code/ri"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict reinstall - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 5; verdict reinstall - -; return; }
  n0="$W_NAME" w0="$W_WB" mk="smr-$RS-$RANDOM"; send_to "$BASE" "$d" "$w0" "$n0" "kept $mk" >/dev/null; stop
  c0="$(hx sha256sum "$(cf "$BASE")/login.email.json" 2>/dev/null | cut -c1-16)"
  hxenv "$BASE" "$CLAUDE_BIN" plugin uninstall datastash@datastash >/dev/null 2>&1
  [[ -z "$(installed "$h" version)" ]] || NOTES+=("the plugin uninstall left it installed")
  hxenv "$BASE" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1
  [[ -n "$(installed "$h" version)" ]] || { bad "the plugin did not install again"; verdict reinstall - -; return; }
  measure
  zero_line_agent "$BASE" "$d" "after the reinstall" || { bad "no working agent after the reinstall: $W_WHY" 5; verdict reinstall "$LINES" -; return; }
  same_agent "$W_NAME" "$W_WB" "$n0" "$w0" || bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 5
  inbox_texts "$BASE" "$d" "$W_WB" | grep -qF "$mk" || bad "the message from before the reinstall is not in the inbox" 5
  c1="$(hx sha256sum "$(cf "$BASE")/login.email.json" 2>/dev/null | cut -c1-16)"
  [[ -n "$c0" && "$c0" == "$c1" ]] || bad "the computer's sign-in record changed (another credential)" 5
  target 0 30 "$(secs "$T0")" 5
  verdict reinstall "$LINES" "$(secs "$T0")"
}
row_second_computer_same_folder() {  # b. two computers (two HOMEs, two sign-ins), the same OS user and folder name
  local f="work-$RS" da db na nb wa wb la lb sa sb na_ nb_
  new_home ca "smdev" "sm-$RS-laptop" && new_home cb "smdev" "sm-$RS-desktop" || { bad "the plugin did not install"; verdict second-computer-same-folder - -; return; }
  da="$H_ca/code/$f"; db="$H_cb/code/$f"; trust ca "$da"; trust cb "$db"
  start ca "$da" || { bad "no session on A"; verdict second-computer-same-folder - -; return; }
  measure
  signin ca "computer A" || { bad "A: the sign-in did not finish: $SIGNIN_WHY" 3; verdict second-computer-same-folder "$LINES" -; return; }
  [[ -n "$BASE" ]] || BASE=ca
  works ca "$da" 90 || bad "A: no working agent: $W_WHY" 3
  na="$W_NAME" wa="$W_WB" na_="$W_LABEL" sa="$(secs "$T0")" la=$LINES
  stop; measure
  start cb "$db" || { bad "no session on B"; verdict second-computer-same-folder "$la+-" "$sa/-"; return; }
  signin cb "computer B" || { bad "B: the sign-in did not finish: $SIGNIN_WHY" 3; verdict second-computer-same-folder "$la+$LINES" "$sa/-"; return; }
  works cb "$db" 90 || bad "B: no working agent: $W_WHY" 3
  nb="$W_NAME" wb="$W_WB" nb_="$W_LABEL" sb="$(secs "$T0")" lb=$LINES
  say "agents: A \"$na_\", B \"$nb_\""
  same_agent "$na" "$wa" "$nb" "$wb" && bad "both computers act as the same agent \"$na\"" 3
  [[ "$na_" =~ -[0-9]+$ || "$nb_" =~ -[0-9]+$ ]] && bad "a label with a number added: A \"$na_\", B \"$nb_\"" 3
  [[ "$na_" == *laptop* && "$nb_" == *desktop* ]] || bad "the labels do not name the computer: A \"$na_\", B \"$nb_\" (target \"$f · laptop\", \"$f · desktop\")" 3
  works_once ca "$da" || bad "A is stranded after B signed in: $W_WHY" 3
  ((la > 2 || lb > 2)) && bad "typed lines A $la, B $lb (target 2 each)" 3
  for x in "$sa" "$sb"; do [[ "$x" != "-" ]] && ((x > 30)) && bad "$x s to a working agent (target 30)" 3; done
  verdict second-computer-same-folder "$la+$lb" "$sa/$sb"
}
row_second_signin() {  # g. the 12-01 shape: the person signs in twice more on a signed-in computer (measured)
  local h d b nb="" wb nm wm mb ms rc i c names dev
  base_ready || { bad "setup: no signed-in computer" 2; verdict second-signin - -; return; }
  h="$(bh)"; eval "dev=\$C_$BASE"; d="$h/code/s"; b="$h/code/by"; trust "$BASE" "$d"; trust "$BASE" "$b"
  start "$BASE" "$d" || { bad "no session"; verdict second-signin - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 2; verdict second-signin - -; return; }
  nm="$W_NAME" wm="$W_WB"; stop
  start "$BASE" "$b" || { bad "no bystander session"; verdict second-signin - -; return; }
  if works "$BASE" "$b" 90; then nb="$W_NAME" wb="$W_WB"; else NOTES+=("the bystander folder got no agent: $W_WHY"); fi
  stop
  mb="smb-$RS-$RANDOM" ms="sms-$RS-$RANDOM"
  [[ -n "$nb" ]] && send_to "$BASE" "$b" "$wb" "$nb" "bystander note $mb" >/dev/null
  send_to "$BASE" "$d" "$wm" "$nm" "own note $ms" >/dev/null
  measure
  for i in 2 3; do
    start "$BASE" "$d" || { bad "no session for sign-in $i"; break; }
    typed_step "dds sync $EMAIL" "[Aa]lready signed in" 120; rc=$?
    ((rc == 0)) || bad "sign-in $i: $(why $rc '"dds sync EMAIL"')" 2
    pane | grep -qF "Check your email" && bad "sign-in $i on a signed-in computer asks for a new code" 2
    stop
  done
  start "$BASE" "$d"
  works "$BASE" "$d" 60 || bad "no working agent after the sign-ins: $W_WHY" 2
  if [[ -n "$W_NAME" ]]; then
    same_agent "$W_NAME" "$W_WB" "$nm" "$wm" || bad "the folder now acts as \"$W_LABEL\", not \"$nm\"" 2
    inbox_texts "$BASE" "$d" "$W_WB" | grep -qF "$ms" || bad "the agent's earlier message is not in its inbox" 2
    [[ -n "$nb" ]] && inbox_texts "$BASE" "$d" "$W_WB" | grep -qF "$mb" && bad "the agent's inbox shows the bystander agent's message" 8
  fi
  c="$(dspy "$BASE" "$d" "sum(1 for c in m.api_json('GET', m.COMPUTERS_PATH, m.login_token(), timeout=20).get('computers', []) if str(c.get('name','')).split(' (')[0] == '$dev' and c.get('state') != 'signed out')" | tail -n 1 | grep -E '^[0-9]+$')"
  if [[ -z "$c" ]]; then bad "the account's computers list could not be read (the one-credential check)" 2
  elif ((c > 1)); then bad "$c sign-in records for this one computer (target one credential)" 2; fi
  names="$(account_names "$BASE" "$d")"
  grep -qE "\"$nm-[0-9]+\"" <<<"$names" && bad "an extra \"$nm-N\" agent was made" 2
  target 2 9999 - 2
  verdict second-signin "$LINES" -
}
row_restart_mid_signin() {  # j. the code is asked, the session restarts, the code is typed in the new session
  local d
  new_home rm "sm-rm" "sm-$RS-rm" || { bad "the plugin did not install"; verdict restart-mid-signin - -; return; }
  d="$H_rm/code/rm"; trust rm "$d"; start rm "$d" || { bad "no session"; verdict restart-mid-signin - -; return; }
  measure
  pace_wait code || { bad "no code slot" 16; verdict restart-mid-signin - -; return; }
  idle; person "dds sync $EMAIL"
  wait_until 'flat | grep -qF "Check your email for a 6-digit code"' 120 || { bad "no \"Check your email\"" 16; verdict restart-mid-signin "$LINES" -; return; }
  ledger_note "$CODE_LEDGER"
  code_to_buffer || { bad "the selftest door gave no code" 16; verdict restart-mid-signin "$LINES" -; return; }
  say "the session restarts before the code is typed"
  kill_session rm
  start rm "$d" || { bad "no session after the restart"; verdict restart-mid-signin "$LINES" -; return; }
  type_code
  if wait_until "signed_in rm" 90; then
    ledger_note "$SIGNIN_LEDGER"; idle
    works rm "$d" 120 || bad "no working agent: $W_WHY" 16
  else bad "the code from before the restart did not sign the computer in: $(show_tail 4 | tr -s ' \n' ' ' | cut -c1-200)" 16; fi
  target 2 30 "$(secs "$T0")" 16
  verdict restart-mid-signin "$LINES" "$(secs "$T0")"
}
row_update_mid_session() {  # k. signed in on the release before (typed as it asks), the release lands while the session
  # runs; in that same session the plugin's command must still run, as dds and as datastash; the same agent after
  local d v1 v2 n0 w0 out form="dds" pre
  new_home up "sm-up" "sm-$RS-up" "pinned:$OLD_TAG@$OLD_SHA" || { bad "the plugin did not install"; verdict update-mid-session - -; return; }
  v1="$(installed "$H_up" version)"; NOTES+=("tested: $v1 updated to $TARGET_VERSION while its session ran")
  printf '{"checked_at": %s, "result": "current"}\n' "$(date +%s)" | hx sh -c 'mkdir -p "$1/state"; cat > "$1/state/self-update.json"' _ "$(cf up)"
  d="$H_up/code/up"; trust up "$d"; start up "$d" || { bad "no session"; verdict update-mid-session - -; return; }
  pre="$(code_form up)"; [[ -n "$pre" ]] && form="datastash"
  signin up "update-mid-session (setup, typed as $v1 asks)" "$form sync $EMAIL" "$pre" || { bad "setup: the sign-in on $v1 did not finish: $SIGNIN_WHY" 9; verdict update-mid-session - -; return; }
  works up "$d" 120 || { bad "setup: no working agent on $v1: $W_WHY" 9; verdict update-mid-session - -; return; }
  n0="$W_NAME" w0="$W_WB"
  for c in dds datastash; do out="$(probe "$c version")"; grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out" && ! grep -qiE "not found" <<<"$out" || NOTES+=("before the update \"$c version\" did not run in the session's shell either"); done
  say "the release lands while the session runs"
  pinned_catalog "$H_up/.sm/catalog" "$TARGET_REF" "$TARGET_SHA"
  printf '{"checked_at": 0, "result": "current"}\n' | hx sh -c 'cat > "$1/state/self-update.json"' _ "$(cf up)"
  measure; T0=$(date +%s)
  probe "datastash self-update --now" | tail -n 4 | sed 's/^/    > /'
  wait_until '[[ "$(installed "$H_up" version)" == "$TARGET_VERSION" ]]' 120 || { bad "harness: the update did not land in 2 minutes (still $(installed "$H_up" version)); nothing measured" 9; verdict update-mid-session "$LINES" -; return; }
  v2="$(installed "$H_up" version)"
  for c in dds datastash; do
    out="$(probe "$c version")"
    if grep -qiE "not found|No such file|Errno" <<<"$out" || ! grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out"; then
      bad "after the update \"$c version\" does not run in the session that was open: $(grep -m1 -iE 'not found|No such|Errno' <<<"$out" | tr -s ' ' | cut -c1-120)" 9
    fi
  done
  works up "$d" 60 || bad "no working agent on $v2: $W_WHY" 9
  [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder acts as \"$W_LABEL\" on $v2, not \"$n0\"" 9
  stop; start up "$d" || bad "no next session"
  works up "$d" 60 || bad "no working agent at the next start: $W_WHY" 9
  [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the next start acts as \"$W_LABEL\", not \"$n0\"" 9
  [[ -n "$BASE" ]] || BASE=up
  verdict update-mid-session "$LINES" "$(secs "$T0")"
}
row_fleet_key() {  # l. the person makes a fleet key (setup); F1 a fresh machine's project folder, F2 a fresh machine's
  # home folder, F3 a machine whose sign-in was revoked (its files left) with the key. Each: 0 lines, working <= 30 s.
  local h d f="fl$RS" out s1="-" s2="-" s3="-" rc ok3=0 x
  base_ready || { bad "setup: no signed-in computer"; verdict fleet-key - -; return; }
  new_home f1 "sm-f1" "sm-$RS-f1" && new_home f2 "fn-$RS" "sm-$RS-f2" && new_home f3 "sm-f3" "sm-$RS-f3" || { bad "setup: the fleet machines did not install"; verdict fleet-key - -; return; }
  trust f1 "$H_f1/code/w"; trust f2 "$H_f2" nogit; trust f3 "$H_f3/code/old"; trust f3 "$H_f3/code/new"
  if start f3 "$H_f3/code/old" && signin f3 "F3 setup (the sign-in that goes stale)"; then
    stop
    hx cp -a "$(cf f3)" "$H_f3/.sm/conf-copy"
    dspy f3 "$H_f3/code/old" 'm.logout_lines()' >/dev/null; say "F3 setup: its sign-in revoked on the server; its files put back"
    hx mv "$(cf f3)" "$H_f3/.sm/conf-after-logout"; hx cp -a "$H_f3/.sm/conf-copy" "$(cf f3)"; ok3=1
  else NOTES+=("F3 setup: the sign-in did not finish: $SIGNIN_WHY"); stop; fi
  h="$(bh)"; d="$h/code/fp"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict fleet-key - -; return; }
  typed_step "dds fleet-key create $f" "dsfk_" 120; rc=$?
  if ((rc != 0)); then
    bad "$(why $rc '"dds fleet-key create"'); the datastash form was used to go on" 10
    typed_step "datastash fleet-key create $f" "dsfk_" 120 >/dev/null
  fi
  # the key goes from the screen straight into each fleet machine's own config folder (mode 600), by pipe only
  pane | grep -oE "dsfk_[A-Za-z0-9_-]{20,}" | tail -n 1 | ( umask 077; for x in f1 f2 f3; do hx mkdir -p "$(cf $x)"; done; tee "$(cf f1)/fleet.key" "$(cf f2)/fleet.key" > "$(cf f3)/fleet.key" )
  tm clear-history -t "$T"; stop
  hx test -s "$(cf f1)/fleet.key" || { bad "setup: the fleet key was not shown" 30; verdict fleet-key - -; return; }
  say "setup: fleet key \"$f\" made and placed in the fleet machines' own config folders (never printed)"
  measure
  if start f1 "$H_f1/code/w"; then T0=$START_AT
    works f1 "$H_f1/code/w" 90 || bad "F1 (fresh machine, project folder): no working agent: $W_WHY" 28
    s1="$(secs "$T0")"; [[ "$s1" != "-" ]] && ((s1 > 30)) && bad "F1: $s1 s (target 30)" 28; stop
  else bad "F1: no session" 28; fi
  if start f2 "$H_f2"; then T0=$START_AT
    works f2 "$H_f2" 90 || bad "F2 (home folder): no working agent: $W_WHY" 4
    s2="$(secs "$T0")"; [[ "$s2" != "-" ]] && ((s2 > 30)) && bad "F2: $s2 s (target 30)" 4; stop
  else bad "F2: no session" 4; fi
  if ((ok3)) && start f3 "$H_f3/code/new"; then T0=$START_AT
    works f3 "$H_f3/code/new" 90 || bad "F3 (stale sign-in): no working agent: $W_WHY" 30
    s3="$(secs "$T0")"; [[ "$s3" != "-" ]] && ((s3 > 30)) && bad "F3: $s3 s (target 30)" 30; stop
  else bad "F3: could not be set up" 30; fi
  ((LINES > 0)) && bad "$LINES typed lines on the fleet machines (target 0)" 30
  verdict fleet-key "$LINES" "$s1/$s2/$s3"
}
row_migration() {  # q. the target's adopt dry run on a fleet-shaped state; a plugin without one FAILs at once
  local out
  base_ready || { bad "setup: no signed-in computer"; verdict migration - -; return; }
  out="$(dsx "$BASE" "$(bh)" adopt --dry-run --help 2>&1 | head -n 5)"
  if ! grep -qiE "dry.?run" <<<"$out" || grep -qiE "unknown|usage: datastash \[|no such command|invalid choice" <<<"$out"; then
    bad "migration dry run maps every agent and changes nothing: the plugin has no adopt dry run (\"datastash adopt --dry-run\" answers: $(head -n 1 <<<"$out" | cut -c1-100)); the fleet-shaped copy cannot be mapped" 2
    STATES+=(3); verdict migration - -; return
  fi
  bad "the plugin has an adopt dry run, but this runner's mapping check is not written yet (XLI-538 adds it with the command)" 2
  verdict migration - -
}
row_expired_credential() {  # p. the computer's credential revoked on the server, its files left: the 2 lines; the same
  # agent and inbox
  local h d n0 w0 mk
  base_ready || { bad "setup: no signed-in computer"; verdict expired-credential - -; return; }
  h="$(bh)"; d="$h/code/ex"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict expired-credential - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 30; verdict expired-credential - -; return; }
  n0="$W_NAME" w0="$W_WB" mk="sme-$RS-$RANDOM"; send_to "$BASE" "$d" "$w0" "$n0" "kept $mk" >/dev/null; stop
  hx cp -a "$(cf "$BASE")" "$h/.sm/conf-copy"
  dspy "$BASE" "$d" 'm.logout_lines()' >/dev/null; say "setup: the credential revoked on the server; its files put back"
  hx mv "$(cf "$BASE")" "$h/.sm/conf-after-revoke"; hx cp -a "$h/.sm/conf-copy" "$(cf "$BASE")"
  measure
  start "$BASE" "$d" || { bad "no session"; verdict expired-credential - -; return; }
  if signin "$BASE" "signing in again"; then
    works "$BASE" "$d" 90 || bad "no working agent after signing in again: $W_WHY" 30
    [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 2
    [[ -n "$W_NAME" ]] && { inbox_texts "$BASE" "$d" "$W_WB" | grep -qF "$mk" || bad "the message from before is not in the inbox" 2; }
  else bad "the sign-in again did not finish: $SIGNIN_WHY" 30; fi
  target 2 30 "$(secs "$T0")" 30
  verdict expired-credential "$LINES" "$(secs "$T0")"
}
row_x530_first_start() {  # 530.1: a new HOME; the first start shows the line; the bare email, then the code; a row back
  local d tab="sm530-$RS" key="k$RANDOM" out
  new_home x1 "sm-x1" "sm-$RS-x1" || { bad "the plugin did not install"; verdict x530-first-start - -; return; }
  d="$H_x1/code/x1"; trust x1 "$d"; start x1 "$d" || { bad "no session"; verdict x530-first-start - -; return; }
  wait_until 'flat | grep -qF "$NOT_SIGNED_IN"' 30 || bad "the first session start does not show \"$NOT_SIGNED_IN\"" 28
  measure
  if signin x1 "530.1 (the bare email, then the code)" "$EMAIL"; then
    [[ -n "$BASE" ]] || BASE=x1
    if works x1 "$d" 90; then
      out="$(printf '{"workbook_id": "%s", "name": "%s", "columns": [{"name": "k", "type": "text"}, {"name": "v", "type": "text"}], "key_column": "k"}' "$W_WB" "$tab" | dsx x1 "$d" api POST /api/v1/agent/tabs - 2>&1)"
      printf '{"workbook_id": "%s", "tab": "%s", "key": "k", "row": {"k": "%s", "v": "setup list %s"}}' "$W_WB" "$tab" "$key" "$RS" | dsx x1 "$d" api POST /api/v1/agent/rows - >/dev/null 2>&1
      out="$(dsx x1 "$d" api GET "/api/v1/agent/rows/key?workbook_id=$W_WB&tab=$tab&key=$key" 2>&1)"
      grep -qF "setup list $RS" <<<"$out" || bad "a row written was not read back: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-160)" 16
    else bad "no working agent after the sign-in: $W_WHY" 16; fi
  else bad "the bare email and the code did not sign in: $SIGNIN_WHY" 28; fi
  ((LINES == 2)) || bad "$LINES typed lines (target 2)" 28
  verdict x530-first-start "$LINES" "$(secs "$T0")"
}
row_x530_signin_again() {  # 530.2: the same sign-in again on a signed-in computer changes nothing
  local h d n0="" w0="" rc
  base_ready || { bad "setup: no signed-in computer"; verdict x530-signin-again - -; return; }
  h="$(bh)"; d="$h/code/x2"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict x530-signin-again - -; return; }
  works "$BASE" "$d" 90 && { n0="$W_NAME" w0="$W_WB"; }
  measure
  # the plugin's own answer, read from the transcript (a later wake can push it off the screen, never out of the transcript)
  typed_step "dds sync $EMAIL" "[Aa]lready signed in.*Nothing changed" 120; rc=$?
  case $rc in
    0) ;;
    3) bad "the plugin's answer to \"dds sync EMAIL\" typed again does not say \"Already signed in ... Nothing changed\"" 2 ;;
    *) bad "$(why $rc '"dds sync EMAIL" typed again')" 2 ;;
  esac
  pane | grep -qF "Check your email" && bad "the same sign-in typed again asks for a new code" 2
  works "$BASE" "$d" 60 || bad "the agent no longer works: $W_WHY" 2
  [[ -n "$n0" && -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 2
  verdict x530-signin-again "$LINES" "$(secs "$T0")"
}
row_x530_not_now() {  # 530.3: "not now" on a new HOME ends the ask; a bare email typed after it is not a sign-in
  local d rc snap r end
  new_home x3 "sm-x3" "sm-$RS-x3" || { bad "the plugin did not install"; verdict x530-not-now - -; return; }
  d="$H_x3/code/x3"; trust x3 "$d"; start x3 "$d" || { bad "no session"; verdict x530-not-now - -; return; }
  wait_until 'flat | grep -qF "$NOT_SIGNED_IN"' 30 || NOTES+=("the not-signed-in line was not on screen")
  measure
  typed_step "not now" "OK, not now" 120; rc=$?
  ((rc == 0)) || bad "$(why $rc '"not now"')" 14
  idle; snap="$(snapnow)"; person "$EMAIL"
  end=$(( $(date +%s) + 120 ))
  while (( $(date +%s) < end )); do sleep 2; dialog; r="$(judge "$snap" "$EMAIL" "Check your email|Asking datastash for a code")"; grep -qx "done=1" <<<"$r" && break; done
  idle 60; sleep 5; r="$(judge "$snap" "$EMAIL" "Check your email|Asking datastash for a code")"
  grep -qx "done=1" <<<"$r" || NOTES+=("the email's turn did not end in 120 s")
  if grep -qx "answered=1" <<<"$r" || pane | grep -qF "Check your email"; then bad "after \"not now\" the bare email still started a sign-in" 14
  else say "530.3: after \"not now\" the bare email is not a sign-in ($(sed -n 's/^verdict=//p' <<<"$r"))"; fi
  signed_in x3 && bad "the computer signed in after \"not now\"" 14
  verdict x530-not-now "$LINES" -
}
compare() {  # compare <command> <dds outcome> <datastash outcome>
  say "both forms, $1: dds \"$2\" / datastash \"$3\""
  if [[ "$2" != "$3" ]]; then bad "$1 works in one form only: dds form: $2; datastash form: $3" 10
  elif [[ "$2" != ok* ]]; then bad "$1: neither form works ($2)" 10; fi
}
taken() { case "$1" in 0) echo "ok: taken by the plugin" ;; 2) echo "went to the model" ;; 3) echo "taken, not the target's answer" ;; *) echo "no end of turn" ;; esac; }
row_both_forms() {  # s. each typed command as "dds X" and as "datastash X" gives the same result
  local dx dy r1 r2 a b out S D form nm rc
  new_home fx "sm-fx" "sm-$RS-fx" && new_home fy "sm-fy" "sm-$RS-fy" || { bad "the plugin did not install"; verdict both-forms - -; return; }
  dx="$H_fx/code/fx"; dy="$H_fy/code/fy"; trust fx "$dx"; trust fy "$dy"
  measure
  start fx "$dx" && signin fx "dds form" "dds sync $EMAIL" "dds sync "; r1=$?; stop
  start fy "$dy" && signin fy "datastash form" "datastash sync $EMAIL" "datastash sync "; r2=$?; stop
  compare "sync EMAIL + sync CODE" "$( ((r1 == 0)) && echo "ok: signed in" || echo "not signed in")" "$( ((r2 == 0)) && echo "ok: signed in" || echo "not signed in")"
  ((r1 == 0 || r2 == 0)) || { verdict both-forms "$LINES" -; return; }
  S=fx D=$dx; ((r1 == 0)) || { S=fy D=$dy; }
  start "$S" "$D" || { bad "no session"; verdict both-forms "$LINES" -; return; }
  typed_step "dds sync $EMAIL" "[Aa]lready signed in" 120; a="$(taken $?)"
  typed_step "datastash sync $EMAIL" "[Aa]lready signed in" 120; b="$(taken $?)"
  compare "sync EMAIL on a signed-in computer" "$a" "$b"
  typed_step "dds status" "" 180; a="$(taken $?)"
  typed_step "datastash status" "" 180; b="$(taken $?)"
  compare "status" "$a" "$b"
  out="$(probe "dds version")"; a="$(grep -qE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$out" && ! grep -qi 'not found' <<<"$out" && echo "ok: runs" || echo "not a command in the session's shell")"
  out="$(probe "datastash version")"; b="$(grep -qE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$out" && ! grep -qi 'not found' <<<"$out" && echo "ok: runs" || echo "not a command in the session's shell")"
  compare "the command in the session's shell (version)" "$a" "$b"
  stop
  for form in dds datastash; do
    start "$S" "$D" || continue
    typed_step "$form main" "" 180; rc=$?
    out="$(probe "datastash main")"
    if ((rc == 0)) && grep -qE "datastash main: yes" <<<"$out"; then eval "m_$form='ok: this session is the main'"
    else eval "m_$form=\"\$(taken $rc); main: \$(grep -qE 'datastash main: yes' <<<\"\$out\" && echo yes || echo no)\""; fi
    stop
  done
  compare "main" "$m_dds" "$m_datastash"
  for form in dds datastash; do
    local fd="$(eval "echo \$H_$S")/code/i-$form"; trust "$S" "$fd"
    start "$S" "$fd" || continue
    typed_step "$form install" "" 180; rc=$?
    if ((rc == 0)) && works "$S" "$fd" 60; then eval "i_$form='ok: a working agent'"; eval "n_$form=\"\$W_NAME\""
    else eval "i_$form=\"\$(taken $rc)\""; works_once "$S" "$fd" && eval "n_$form=\"\$W_NAME\"" || eval "n_$form=''"; fi
    typed_step "$form name nm-$form-$RS" "nm-$form-$RS" 180; rc=$?
    eval "nn_$form=\"\$(taken $rc)\""
    stop
  done
  compare "install" "$i_dds" "$i_datastash"
  compare "name NEW" "$nn_dds" "$nn_datastash"
  start "$S" "$D" || true
  for form in dds datastash; do
    eval "nm=\$n_$form"
    [[ -n "$nm" ]] || { eval "r_$form='no agent to remove'"; continue; }
    typed_step "$form remove $nm" "" 180; rc=$?
    if account_names "$S" "$D" | grep -qF "\"$nm\""; then eval "r_$form=\"\$(taken $rc); still on the account\""
    else eval "r_$form='ok: removed'"; removed "agent $nm (made by this run): typed \"$form remove\""; fi
  done
  compare "remove" "$r_dds" "$r_datastash"
  for form in dds datastash; do  # the question only, answered no: nothing is deleted here
    typed_step "$form uninstall" "$UNINSTALL_Q" 180; rc=$?
    eval "u_$form=\"\$(taken $rc)\""
    if ((rc == 0)); then idle; type_raw "no"; say "typed: no"; sleep 5; idle; fi
  done
  compare "uninstall (the question)" "$u_dds" "$u_datastash"
  signed_in "$S" || bad "the computer is signed out after the uninstall question was answered no" 10
  verdict both-forms "$LINES" -
}
UNINSTALLED=""
sign_in_left() {  # after the uninstall, by the product's own word only (no file is read): the installed plugin's login
  # check and doctor, inside the row's temp HOME; prints the reason the computer is not clean, nothing when it is
  local h p inst=0 d; eval "h=\$H_$1"; p="$(installed "$h" path)"; d="$(cf "$1")/.."
  [[ -n "$p" ]] && inst=1
  { ((inst)) && { dsx "$1" "$d" login --check; dsx "$1" "$d" doctor; }; } 2>/dev/null | sm after-uninstall "$inst"
}
uninstall_yes() {  # after the uninstall question: "yes", then everything is deleted; the account noted as deleted
  idle; type_raw "yes"; say "typed: yes"
  wait_until 'flat | grep -qF "Everything in datastash is deleted"' 400 || { say "the uninstall did not say everything is deleted"; show_tail; return 1; }
  sm owned "$OWNED" deleted "$ACCOUNT"; DELETED=1
  removed "account $ACCOUNT (made by this run): everything in it, by the typed uninstall ($1) + yes"
}
row_uninstall() {  # i1. "dds uninstall" + yes: everything gone; no sign-in left
  local d rc
  base_ready || { bad "setup: no signed-in computer"; verdict uninstall - -; return; }
  d="$(bh)/code/ui"; trust "$BASE" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict uninstall - -; return; }
  measure
  typed_step "dds uninstall" "$UNINSTALL_Q" 180; rc=$?
  if ((rc == 0)); then
    uninstall_yes "dds uninstall" || bad "dds uninstall + yes did not say everything is deleted" 12
  else
    bad "$(why $rc '"dds uninstall"')" 12
    idle; type_raw "/datastash:uninstall"; say "cleanup: typed /datastash:uninstall (the plugin's own slash command; not counted)"
    wait_until 'flat | grep -qF "$UNINSTALL_Q"' 120 && uninstall_yes "/datastash:uninstall"
  fi
  if ((DELETED)); then UNINSTALLED="$(sign_in_left "$BASE")"; UNINSTALLED="${UNINSTALLED:-none}"
    [[ "$UNINSTALLED" == none ]] || bad "after the uninstall: $UNINSTALLED" 12; fi
  verdict uninstall "$LINES" -
}
row_reinstall_new_account() {  # i2: open owner decision; never measured (no code is asked for it)
  result reinstall-new-account BLOCKED-ON-OWNER - - - "waits on the owner's open decision \"should the emailed code create an account\": today the code sign-in only finds an account, so a new account after the uninstall cannot be made by the 2 typed lines; not measured, no code asked"
}
row_x530_uninstall_clean() {  # 530.4: after the uninstall no sign-in material remains (row i1's, else its own)
  local d
  if [[ -z "$UNINSTALLED" ]]; then
    base_ready || { bad "setup: no signed-in computer"; verdict x530-uninstall-clean - -; return; }
    d="$(bh)/code/x4"; trust "$BASE" "$d"; start "$BASE" "$d" || { bad "no session"; verdict x530-uninstall-clean - -; return; }
    idle; type_raw "/datastash:uninstall"
    wait_until 'flat | grep -qF "$UNINSTALL_Q"' 120 && uninstall_yes "/datastash:uninstall" || { bad "the uninstall did not finish" 12; verdict x530-uninstall-clean - -; return; }
    UNINSTALLED="$(sign_in_left "$BASE")"; UNINSTALLED="${UNINSTALLED:-none}"
  fi
  [[ "$UNINSTALLED" == none ]] || bad "after the uninstall: $UNINSTALLED" 12
  verdict x530-uninstall-clean - -
}
mac_home() {  # a temp HOME made by this run on the Mac (mktemp, with this run's marker); refused otherwise
  local mh
  MAC_HOME="/nonexistent"
  mh="$(ssh -o BatchMode=yes -o ConnectTimeout=20 "$SM_MAC_SSH" 'mktemp -d /tmp/sm-home-XXXXXXXX')" || return 1
  [[ "$mh" == /tmp/sm-home-* ]] || { say "refused: \"$mh\" is not a temp HOME of this run"; return 1; }
  MAC_HOME="$mh"
  printf '%s\n' "$RUNID" | hx sh -c 'cat > "$HOME/.setup-matrix-home"; mkdir -p "$HOME/.sm" "$HOME/tmp"'
  [[ "$(hx sh -c 'echo $HOME; cat $HOME/.setup-matrix-home')" == "$mh"$'\n'"$RUNID" ]] || { MAC_HOME=""; say "refused: the Mac commands would not run inside this run's temp HOME"; return 1; }
  hx sh -c 'cat > "$HOME/.sm/setup_matrix.py"' < "$SMPY"
}
row_fresh_mac() {  # r1. a fresh Mac user (a temp HOME this run made): 2 lines to a working agent
  [[ "$LANE" == m && -n "${SM_MAC_SSH:-}" ]] || { result fresh-mac "NOT RUN" - - - "needs the Mac test user (SM_MAC_SSH); never run on Linux"; return; }
  local d
  new_home mf "$(ssh -o BatchMode=yes "$SM_MAC_SSH" id -un)" "sm-$RS-mac" || { bad "the Mac temp HOME could not be made"; verdict fresh-mac - -; return; }
  d="$H_mf/code/app"; trust mf "$d"; start mf "$d" || { bad "no session"; verdict fresh-mac - -; return; }
  measure
  signin mf "fresh Mac" || { bad "the sign-in did not finish: $SIGNIN_WHY" 28; verdict fresh-mac "$LINES" -; return; }
  works mf "$d" 120 || bad "no working agent: $W_WHY" 16
  target 2 30 "$(secs "$T0")" 16
  BASE=mf; verdict fresh-mac "$LINES" "$(secs "$T0")"
}
row_laptop_sleep() {  # r2. only this row's own session processes are frozen (SIGSTOP), then thawed: working <= 60 s
  [[ "$LANE" == m && -n "${SM_MAC_SSH:-}" ]] || { result laptop-sleep "NOT RUN" - - - "needs the Mac test user (SM_MAC_SSH); never run on Linux"; return; }
  local d pids
  base_ready || { bad "setup: no signed-in Mac HOME"; verdict laptop-sleep - -; return; }
  d="$(bh)/code/sl"; trust "$BASE" "$d"; start "$BASE" "$d" || { bad "no session"; verdict laptop-sleep - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent before the sleep" 30; verdict laptop-sleep - -; return; }
  pids="$(hx sh -c 't() { echo $1; for c in $(pgrep -P $1); do t $c; done; }; t $(tmux display-message -p -t "$1" "#{pane_pid}") | tr "\n" " "' _ "$T")"
  [[ -n "${pids// /}" ]] || { bad "setup: the session's processes were not found"; verdict laptop-sleep - -; return; }
  hx sh -c "kill -STOP $pids"; sleep "${SM_SLEEP_SECONDS:-120}"; hx sh -c "kill -CONT $pids"
  measure; T0=$(date +%s)
  works "$BASE" "$d" 120 || bad "no working agent after the wake: $W_WHY" 30
  target 0 60 "$(secs "$T0")" 30
  verdict laptop-sleep "$LINES" "$(secs "$T0")"
}

# ================================================================ a lane (its own process, account and tmux server)
removed() { printf '%s\n' "$*" | sm mask >> "$RESULTS/removed-$LANE.txt"; say "removed: $*"; }
lane_main() {
  LANE="$1"; shift
  ACCOUNT="${SM_LANE_LABEL:-}"; EMAIL="selftest-oauth-$ACCOUNT@example.invalid"; DELETED=0
  [[ "$ACCOUNT" =~ ^sm-[0-9]{12}-[a-z][0-9]{1,3}$ ]] && sm owned "$OWNED" mine "$ACCOUNT" \
    || { echo "CAN'T RUN: lane $LANE's label is not an account this runner made"; exit 2; }
  RS="$(date -u +%d%H%M)$LANE"; RESULTS="$LOGDIR/results"; mkdir -p "$RESULTS"
  TARGET_CATALOG="$MARKET"; [[ "$FROM" == local ]] && TARGET_CATALOG="pinned:$TARGET_REF@$TARGET_SHA"
  if [[ "$LANE" == m ]]; then mac_transport; else local_transport
    TMUXDIR="$(sm new-home "$ROOT" "$RUNID" "$LANE-tmux")" || exit 2
    tm new-session -d -s keep "sleep 86400"; fi  # keeps the lane's tmux server (and a code buffer) across a killed session
  trap lane_end EXIT; trap 'exit 130' INT TERM; trap '' PIPE
  say "lane $LANE: account \"$ACCOUNT\" (made for this run); rows: $*"
  local r; for r in "$@"; do run_row "$r"; done
}
lane_end() {  # pass, fail or stopped: the account goes (typed uninstall + yes), then every HOME of the lane
  trap - EXIT; trap '' INT TERM
  local id
  ((DELETED)) || delete_account || say "cleanup: the account \"$ACCOUNT\" was NOT deleted; the next run (or --cleanup) deletes it"
  BASE=""; for id in "${ROW_HOMES[@]}"; do drop_home "$id"; done; ROW_HOMES=()
  if [[ "$LANE" != m ]]; then
    tm kill-server 2>/dev/null
    sm remove-home "$ROOT" "$RUNID" "$TMUXDIR" 2>/dev/null
  fi
  say "lane $LANE done"
}
delete_account() {  # the lane's account: from the lane's signed-in computer, else a fresh one signed in for it
  sm owned "$OWNED" mine "$ACCOUNT" || return 0
  say "===== cleanup: delete the account \"$ACCOUNT\" (made by this runner) with the plugin's own /datastash:uninstall + yes"
  local id="$BASE" d
  if [[ -z "$id" ]] || ! signed_in "$id" || [[ -z "$(account_names "$id" "$(eval "echo \$H_$id")")" ]]; then
    id=jan; new_home jan "sm-jan" "sm-$RS-jan" || return 1
    trust jan "$H_jan/code/jan"; start jan "$H_jan/code/jan" || return 1
    MEAS=0; signin jan "cleanup sign-in" || { stop; return 1; }; stop
  fi
  d="$(eval "echo \$H_$id")/code/janitor"; trust "$id" "$d"
  start "$id" "$d" || return 1
  idle; type_raw "/datastash:uninstall"
  wait_until 'flat | grep -qF "$UNINSTALL_Q"' 120 && uninstall_yes "/datastash:uninstall"; local rc=$?
  stop; return $rc
}

# ================================================================ the whole run
lanes_of() { sm rows | awk -F'\t' -v want=" $* " 'want == "  " || index(want, " " $1 " ") { r[$2] = r[$2] " " $1 } END { for (l in r) print l r[l] }' | sort; }
main() {
  local rows=() cleanup=0 r
  while (($#)); do
    case "$1" in
      --row) rows+=("${2:-}"); shift 2 ;;
      --list) sm rows; exit 0 ;;
      --cleanup) cleanup=1; shift ;;
      -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
      *) echo "unknown argument: $1"; exit 2 ;;
    esac
  done
  for r in "${rows[@]}"; do sm rows | cut -f1 | grep -qx -- "$r" || { echo "no such row: $r (--list)"; exit 2; }; done
  command -v tmux >/dev/null && command -v flock >/dev/null && [[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: tmux, flock or claude missing"; exit 2; }
  [[ -r "$SECRET_FILE" ]] || { echo "CAN'T RUN: no selftest secret file"; exit 2; }
  grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' "$CLAUDE_ENV" 2>/dev/null || { echo "CAN'T RUN: no Claude login file"; exit 2; }
  curl -fsS -o /dev/null --max-time 20 https://getdatastash.com/.well-known/oauth-authorization-server || { echo "CAN'T RUN: getdatastash.com does not answer"; exit 2; }
  resolve_target
  T_START=$(date +%s); STAMP="$(date -u +%Y%m%d-%H%M%SZ)"; LABELSTAMP="$(date -u +%y%m%d%H%M%S)"
  RUNID="sm-$STAMP-$$"
  ROOT="$(mktemp -d /tmp/ds-sm-XXXXXX)" && chmod 700 "$ROOT" && printf '%s\n' "$RUNID" > "$ROOT/.setup-matrix-home" || { echo "CAN'T RUN: no root"; exit 2; }
  LOGDIR="$PROOFS/setup-matrix-$STAMP-logs"; PROOF="$PROOFS/setup-matrix-$STAMP.md"
  mkdir -p "$LOGDIR/results" || { echo "CAN'T RUN: no log folder"; exit 2; }
  export ROOT RUNID LOGDIR
  exec > >(sm mask | tee -a "$LOGDIR/run.log") 2>&1
  trap main_end EXIT; trap 'exit 130' INT TERM
  say "===== setup list (XLI-529): plugin $TARGET_VERSION ($TARGET_REF at ${TARGET_SHA:0:7}, $FROM), the release before: $OLD_TAG; against https://getdatastash.com"
  say "Claude Code $("$CLAUDE_BIN" --version 2>/dev/null | head -n 1); logs: $LOGDIR"
  local left label k=0 pids=() queue=() line lane l rc p still waiting="" last=0
  local deadline=$(( T_START + ${SM_DEADLINE_MIN:-60} * 60 )) slot_wait=$(( ${SM_SLOT_WAIT_MIN:-20} * 60 ))
  stale_roots
  left="$(sm owned "$OWNED" left)"
  if [[ -n "$left" ]]; then
    say "this runner's own leftover accounts (an earlier run made them and did not delete them): deleting"
    for label in $left; do k=$((k + 1)); ( SM_LANE_LABEL="$label" exec "$0" --lane "z$k" ) > >(sm mask > "$LOGDIR/cleanup-$label.log") 2>&1 & pids+=($!); done
    wait "${pids[@]}" 2>/dev/null; pids=()
  fi
  ((cleanup)) && { PROOF=""; return 0; }
  while read -r line; do
    lane="${line%% *}"
    if [[ "$lane" == m && -z "${SM_MAC_SSH:-}" ]]; then
      for l in ${line#m}; do printf '%s\tNOT RUN\t-\t-\t\t%s\n' "$l" "needs the Mac test user (SM_MAC_SSH); never run on Linux" > "$LOGDIR/results/$l.tsv"; done
      continue
    fi
    queue+=("$line")
  done < <(lanes_of "${rows[@]}")
  while ((${#queue[@]})) || ((${#pids[@]})); do
    still=(); for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && still+=("$p"); done; pids=("${still[@]}")
    if ((${#queue[@]})) && (( $(date +%s) <= deadline )) && (( $(date +%s) - last >= 60 || ${#waiting} == 0 )); then
      line="${queue[0]}"; lane="${line%% *}"; k=$((k + 1)); last=$(date +%s)
      label="$(sm label "$LABELSTAMP" "$lane" "$k")"
      acquire "$label"; rc=$?
      if ((rc == 0)); then
        waiting=""
        say "lane $lane:${line#"$lane"} (account \"$label\", made now)"
        # shellcheck disable=SC2086
        ( SM_LANE_LABEL="$label" exec "$0" --lane $line ) > >(sm mask > "$LOGDIR/lane-$lane.log") 2>&1 &
        pids+=($!); queue=("${queue[@]:1}"); continue
      fi
      [[ -n "$waiting" ]] || { waiting=$(date +%s); say "no account for lane $lane now: $ACQ_WHY; its rows wait for a slot this run frees"; }
      if ((rc == 3)) || { ((${#pids[@]} == 0)) && (( $(date +%s) - waiting > slot_wait )); }; then
        for l in ${line#"$lane"}; do printf '%s\tFAIL\t-\t-\t\t%s\n' "$l" "can't run: no throwaway account ($ACQ_WHY)" | sm mask > "$LOGDIR/results/$l.tsv"; done
        queue=("${queue[@]:1}"); waiting=""
      fi
    elif ((${#queue[@]})) && (( $(date +%s) > deadline )); then
      for line in "${queue[@]}"; do for l in ${line#* }; do printf '%s\tFAIL\t-\t-\t\t%s\n' "$l" "did not start before the deadline (no free account slot)" > "$LOGDIR/results/$l.tsv"; done; done
      queue=()
    fi
    if (( $(date +%s) > deadline + 900 )) && ((${#pids[@]})); then
      say "the deadline passed: the lanes still running are stopped (each still deletes its own account)"
      for p in "${pids[@]}"; do kill -TERM "$p" 2>/dev/null; done
      wait "${pids[@]}" 2>/dev/null; pids=()
    fi
    sleep 10
  done
  RUN_SECONDS=$(( $(date +%s) - T_START ))
  sm report "$LOGDIR/results" "$PROOF" "$STAMP" "$RUN_SECONDS" "${rows[@]}"
}
drop_root() {  # drop_root <root> <run id>: that run's lanes' tmux servers and processes stop, its HOMEs and root go
  local root="$1" run="$2" f h
  for f in "$root"/*-tmux/; do [[ -S "${f}tmux-$(id -u)/sm" ]] && TMUX_TMPDIR="${f%/}" tmux -L sm kill-server 2>/dev/null; done
  pkill -f "$root/" 2>/dev/null; sleep 1; pkill -9 -f "$root/" 2>/dev/null
  for f in "$root"/*/; do [[ -d "$f" ]] || continue; for h in "$f"*/; do [[ -d "$h" ]] && sm remove-home "$root" "$run" "$h" 2>/dev/null && say "removed a HOME a stopped lane left: ${h#$root/}"; done; sm remove-home "$root" "$run" "${f%/}" 2>/dev/null; done
  sm remove-root "$root" "$run"
}
stale_roots() {  # the roots a killed run of this runner left (its marker names a process that is gone): removed
  local r run pid
  for r in /tmp/ds-sm-*/; do
    r="${r%/}"; [[ -O "$r" && -f "$r/.setup-matrix-home" ]] || continue
    run="$(cat "$r/.setup-matrix-home")"; [[ "$run" =~ ^sm-[0-9]{8}-[0-9]{6}Z-([0-9]+)$ ]] || continue
    pid="${BASH_REMATCH[1]}"; [[ "$r" == "${ROOT:-}" ]] && continue
    { tr '\0' ' ' < "/proc/$pid/cmdline"; } 2>/dev/null | grep -q 'setup-matrix\.sh' && continue
    if drop_root "$r" "$run"; then say "removed the root a killed run left ($run): its sessions, HOMEs and sign-ins"
    else say "the root a killed run left ($run) is NOT removed (it still holds files)"; fi
  done
}
main_end() {  # always: the root goes (only this run's), then the list of every file the run left and the secret scan
  trap - EXIT
  local rc=0 f left scanrc
  drop_root "$ROOT" "$RUNID" && say "the run's root is removed" || { say "the run's root is NOT removed (it still holds files)"; rc=1; }
  left="$(sm leftovers "$T_START" "$LOGDIR" ${PROOF:+"$PROOF"} "$STATE_DIR" "$ROOT" $(ls -d "$REAL_HOME"/trash/*ds-sm-"${ROOT##*ds-sm-}"* 2>/dev/null) $(ls -d /tmp/claude-"$(id -u)"/*ds-sm-"${ROOT##*ds-sm-}"* 2>/dev/null))"
  say "files this run left ($(grep -c . <<<"$left")):"; sed "s#^$REAL_HOME#~#; s/^/    /" <<<"$left"
  { cat "$SECRET_FILE" 2>/dev/null; echo; sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$CLAUDE_ENV" | tr -d "\"'\r"; } \
    | sm scan $(grep . <<<"$left" | tr '\n' ' ') > >(sed "s#$REAL_HOME#~#" | tee "$LOGDIR/scan.txt"); scanrc=$?
  sleep 1
  if ((scanrc)); then rc=1; echo "SECRET SCAN: FAIL (file and line above; no text printed)"; else echo "SECRET SCAN: clean"; fi
  [[ -n "${PROOF:-}" && -f "$PROOF" ]] && { printf '\nFiles this run left: %s (the proof, the masked logs, the shared ledgers); secret scan of all of them (%s): %s\n' \
    "$(grep -c . <<<"$left")" "no secret in any output" "$( ((scanrc)) && echo FAIL || echo clean)" >> "$PROOF"
    grep -qE '\| (FAIL|NOT RUN|BLOCKED-ON-OWNER) \|' "$PROOF" && rc=1; }
  exit $rc
}

if [[ "${1:-}" == --lane ]]; then shift; lane_main "$@"; exit $?; fi
main "$@"
