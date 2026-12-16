#!/usr/bin/env bash
# e2e-subfolder-agent.sh (XLI-515; XLI-556 one sign-in per computer): the 12-01 case, typed into a real interactive
# Claude Code on a throwaway HOME. An agent login (a server login, no desktop) signs in by emailed code in its home folder;
# then a session in a folder under it (~/x, a plain folder, not a git repo) types the sign-in again. Before 1.0.86 that
# registered a NEW keyed agent "x" and the Stop hook said "this folder has no datastash agent ... Type /datastash:install".
# XLI-556 (1.0.97) rules: the computer has one sign-in and no per-agent key files; each folder is one agent on it, made
# by datastash on first use (inside a git repo the repo root; else the session's exact start folder, so the plain ~/x is
# its own folder agent "x"); names are labels ("x · COMPUTER" when shared), never "-2". Steps:
#   1. a session in the home folder: datastash sync EMAIL, datastash sync CODE: the computer is signed in (the email
#      sign-in and the computer sign-in recorded, no per-agent key file); doctor there says the folder is its folder
#      agent (named as the login, a new name every run) and the server lists that agent.
#   2. a NEW session in ~/x: its session start, then datastash sync EMAIL again (the incident), then one ordinary turn
#      (its end runs the Stop hook). XLI-530 (1.0.94) item 1: the sign-in typed again with the same email changes
#      nothing: no code, and the one line "Already signed in on <computer>. Nothing changed; nothing more to do." (on
#      the computer sign-in no keyed agent is named).
# PASS when, after step 2: still no per-agent key file and the sign-in records kept; the server lists the home folder's
# agent once and at most one new agent for ~/x ("x" or its label; never a second one); doctor run in ~/x says the
# folder is "x" (its folder agent); no hook line said "this folder has no datastash agent" or 0.9.x. The code is read
# through datastash's selftest door for the selftest test account (as test/e2e-email-timing.sh; never printed).
# The throwaway HOME's datastash folder is set with DATASTASH_CONFIG_DIR (inside that HOME).
# Options: E2E_REF (git ref of this repo to install; default: the working tree; E2E_REF=v1.0.85 shows the old FAIL),
#   E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env), E2E_SELFTEST_SECRET_FILE (default
#   /home/xpm/handover/selftest-oauth.secret), E2E_ACCOUNT (default plugin-e2e).
# Exit 0 PASS, 1 FAIL, 2 can't run here. Cleanup, pass or fail (as test/e2e-real.sh Z): every agent this run made is
# removed with a typed "datastash remove NAME", each typed from one cleanup folder "e2e-cleanup" in the run's scratch
# dir; then the server's list must hold none of this run's agents (only this run's cleanup agent may stay); tmux
# sessions end, the throwaway HOME goes to ~/trash.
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
  # XLI-556: on the computer sign-in no keyed agent is named here (_guard_head: agent_for is None), so the line is
  # "Already signed in on COMPUTER."
  local line="says: datastash: Already signed in on $COMPUTER. Nothing changed; nothing more to do." n0
  n0="$(count "$line")"
  type_line "datastash sync $EMAIL"
  if wait_until '[[ "$(count "'"$line"'")" -gt '"$n0"' ]]' 180; then pass "$1: shown \"Already signed in on $COMPUTER. Nothing changed; nothing more to do.\""
  else fail "$1: the Already signed in line is not shown"; show_tail; return 1; fi
  flat | grep -qF "Check your email for a 6-digit code" && { fail "$1: a code was asked for"; return 1; }
  pass "$1: no code asked for"
  return 0
}
PLUGIN="$CAT/plugins/datastash/scripts/datastash"
dsx() {  # dsx <folder> ARGS...: the plugin's datastash command, run in that folder on this throwaway HOME
  local d="$1"; shift
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" timeout 120 env -i PATH="$CLEAN_PATH" HOME="$H" USER="$LOGIN" LOGNAME="$LOGIN" DATASTASH_CONFIG_DIR="$DS" \
    CLAUDE_PROJECT_DIR="$d" python3 "$PLUGIN" "$@" 2>&1)
}
dspy() {  # dspy <folder> <python expression over m>: a value from the plugin's own code, in that folder on this HOME
  (cd "$1" && python3 -I "$HERE/e2e_fresh.py" timeout 60 env -i PATH="$CLEAN_PATH" HOME="$H" USER="$LOGIN" LOGNAME="$LOGIN" DATASTASH_CONFIG_DIR="$DS" \
    CLAUDE_PROJECT_DIR="$1" python3 -I - "$PLUGIN" "$2" 2>/dev/null <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))
PY
  ) | tail -n 1
}
key_files() {  # the per-agent key files' names in this HOME's datastash folder, read by the plugin's own code ("[]": none)
  dspy "$H" 'm.json.dumps(sorted(n for n in (m.os.listdir(m.CONF) if m.os.path.isdir(m.CONF) else []) if m.re.fullmatch(r"agent-.+[.]key", n)))'
}
signin_kept() {  # signin_kept <folder> <name>: XLI-556, in the plugin's own words: no per-agent key here ("datastash
  # status": no keyed agent, only this folder's own line, "NAME": ... this folder's agent on this computer's sign-in (no key
  # of its own) (XLI-624), and no per-agent key file); the email sign-in and the computer sign-in
  # recorded; doctor in that folder: signed in, and the folder is "<name>", its folder agent on the computer's sign-in
  local st doc
  st="$(dsx "$1" status)"; doc="$(dsx "$1" doctor)"
  local lab  # XLI-1096: the status line shows the plugin's own agent_label (the folder-identity label, else the name)
  lab="$(dspy "$1" 'm.agent_label(m.folder_agent_here(m.os.environ["CLAUDE_PROJECT_DIR"]))' | tail -n 1)"
  python3 -I -c 'import re, sys
lines = [l for l in sys.stdin.read().splitlines() if l.strip()]
want = "^\"" + re.escape(sys.argv[1]) + "\": workbook [^;]+; this folder.s agent on this computer.s sign-in \\(no key of its own\\); "
sys.exit(0 if len(lines) == 1 and re.match(want, lines[0]) else 1)' "${lab:-$2}" <<<"$st" || { say "  status: $(head -n 2 <<<"$st" | tr '\n' ' ')"; return 1; }
  [[ "$(key_files)" == "[]" ]] || { say "  per-agent key files: $(key_files)"; return 1; }
  [[ "$(dspy "$1" 'm.os.path.exists(m.EMAIL_LOGIN_FILE) and m.computer_cred()')" == True ]] || { say "  the sign-in records are not both there"; return 1; }
  grep -q "^ok: sign-in: this computer is signed in" <<<"$doc" \
    && grep -qF "ok: agent: this folder is \"$2\" (its folder agent on this computer's sign-in" <<<"$doc" \
    || { grep -E "^[a-z]+: (sign-in|agent):" <<<"$doc" | sed 's/^/    | /'; return 1; }
}
account() {  # the test account's agents on the server, [[id, name], ...], read with this computer's own sign-in; else nothing
  dspy "$H" 'm.json.dumps([[a["id"], a["name"]] for a in m._login_list()["agents"]])' | grep -E '^\['
}
X_BEFORE=""  # the ids of the account's agents named "x" (or "x · ...") before this run's ~/x session; set after step 1
run_agents() {  # this run's agents on the account, one name each: the home folder's ("$LOGIN" or its label) and, once
  # X_BEFORE is set, any "x" agent made since (other runs' "x" agents are never this run's)
  account | python3 -I -c 'import json,sys
login, before = sys.argv[1], sys.argv[2]
for i, n in json.load(sys.stdin):
    b = n.split(" · ", 1)[0]
    if b == login or (before and b == "x" and i not in json.loads(before)):
        print(n)' "$LOGIN" "$X_BEFORE"
}
x_ids() { account | python3 -I -c 'import json,sys; print(json.dumps(sorted(i for i, n in json.load(sys.stdin) if n.split(" · ", 1)[0] == "x")))'; }
named() {  # named <name>: how many agents on the whole account are "<name>" or its label (for this run's own unique names)
  account | python3 -I -c 'import json,sys; print(sum(1 for _, n in json.load(sys.stdin) if n.split(" · ", 1)[0] == sys.argv[1]))' "$1"
}
new_x() { run_agents | python3 -I -c 'import sys; print(sum(1 for l in sys.stdin if l.rstrip("\n").split(" · ", 1)[0] == "x"))'; }
CLEANUP="$WORK/e2e-cleanup"  # PM ruling 12-02 (as test/e2e-real.sh Z): every remove is typed from this one folder
remove_all() {  # the test account back at rest: every agent this run made, one typed "datastash remove NAME" each, typed
  # in a session in the cleanup folder (a call from an agent's own folder makes that folder's agent again); then the list
  [[ "$(dspy "$H" 'm.computer_cred()')" == True ]] || { say "cleanup: this computer is not signed in: nothing to remove"; return 0; }
  local m names=()
  tmux kill-session -t "$T" 2>/dev/null
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null  # stop this run's own listeners first: a running listener makes its folder an agent again after a remove
  mkdir -p "$CLEANUP" && git -C "$CLEANUP" init -q
  python3 -I - "$H/.claude.json" "$CLEANUP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d.setdefault("projects", {})[sys.argv[2]] = {"hasTrustDialogAccepted": True}
json.dump(d, open(sys.argv[1], "w"))
PY
  start cleanup "$CLEANUP" || { fail "cleanup: no session in the cleanup folder"; return 1; }
  mapfile -t names < <(run_agents)
  for m in "${names[@]}"; do
    [[ -n "$m" ]] || continue
    idle
    type_line "datastash remove $m"
    if wait_until "flat | grep -qF -e '$m is removed from datastash.' -e '\"$m\" is removed from datastash.'" 120; then say "cleanup: $m removed"
    else fail "cleanup: \"datastash remove $m\" did not say it was done"; show_tail; fi
  done
  idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null
  local all; all="$(account)"
  say "cleanup: the account's agents on the server after the removes: $(python3 -I -c 'import json,sys; print(", ".join(n for _, n in json.load(sys.stdin)))' <<<"${all:-[]}")"
  if [[ -z "$all" ]]; then fail "cleanup: the account's agent list could not be read from the server"
  elif [[ -n "$(run_agents)" ]]; then fail "cleanup: this run's agents are still on the test account: $(run_agents | tr '\n' ',' | sed 's/,$//')"
  else pass "cleanup: none of this run's agents is on the test account"; fi
  # cleanup agents stay until XLI-557b (as test/e2e-real.sh); only this computer's own cleanup label is allowed
  say "cleanup: this run's cleanup agent left (allowed, exact label only): $(python3 -I -c 'import json,sys
print(", ".join(n for _, n in json.load(sys.stdin) if n in ("e2e-cleanup · " + sys.argv[1],)) or "none")' "$COMPUTER" <<<"${all:-[]}")"
}

# 1. the home folder's agent, on this agent login
start home "$H" || exit 1
say "== 1: sign-in in the home folder (agent login $LOGIN)"
if sign_in "home"; then
  [[ -n "$COMPUTER" ]] || fail "1: the success block names no computer"
  # XLI-556: no per-agent key; the computer's one sign-in; this folder is its folder agent, made by datastash on first use
  if signin_kept "$H" "$LOGIN"; then pass "1: no per-agent key file; the email sign-in and the computer sign-in are recorded; doctor: the home folder is its folder agent \"$LOGIN\""
  else fail "1: per-agent key files here, or the sign-in records or the home folder's agent are not as wanted"; remove_all; exit 1; fi
  if wait_until '[[ "$(named "$LOGIN")" == 1 ]]' 60; then pass "1: the server lists the home folder's agent \"$LOGIN\" once"
  else fail "1: the server lists the home folder's agent \"$LOGIN\" $(named "$LOGIN") times (want once): $(run_agents | tr '\n' ',')"; remove_all; exit 1; fi
else remove_all; exit 1; fi
X_BEFORE="$(x_ids)"
[[ -n "$X_BEFORE" ]] || { fail "1: the account's agent list could not be read from the server"; remove_all; exit 1; }
idle; type_line "/exit"; sleep 3; tmux kill-session -t "$T" 2>/dev/null

# 2. the incident: a new session in ~/x, its session start, the emailed-code sign-in, one ordinary turn
start sub "$SUB" || { remove_all; exit 1; }
say "== 2: a session in ~/x types the sign-in again"
sleep 10  # the session start's background setup (1.0.85: registered "x" here by itself)
sign_in_again "x" || true
sleep 8
idle
type_line "Reply with just the word ok."
wait_until 'flat | grep -qiE "(^| )ok( |$)"' 120 || say "note: no model reply seen (the Stop hook runs at the turn's end either way)"
idle; sleep 12  # the Stop hook's listener restart
# XLI-556: ~/x (not in a git repo) is its own folder agent "x" on the computer's sign-in; the home folder keeps its own
got="$(run_agents | tr '\n' ',' | sed 's/,$//')"; say "2: this run's agents on the server: ${got:-none}"
if [[ "$(named "$LOGIN")" == 1 && "$(named "$LOGIN-2")" == 0 && "$(new_x)" -le 1 ]]; then
  pass "2: no extra agent: the server lists \"$LOGIN\" once and at most one new \"x\" (~/x's own folder agent), no \"-2\""
else fail "2: this run's agents after the ~/x sign-in: '$got' (want \"$LOGIN\" once and at most one new \"x\")"; fi
if flat | grep -qiE "this folder has no datastash agent|0\.9\.x|older login"; then
  fail "2: a hook line said this folder has no agent (or 0.9.x)"; pane | grep -iE "no datastash agent|0\.9" | sed 's/^/    | /'
else pass "2: no \"no agent\" or 0.9.x line"; fi
doc="$(dsx "$SUB" doctor | grep -F "agent: " | head -n 1)"
if signin_kept "$SUB" "x"; then pass "2: still no per-agent key file and the sign-in records kept; doctor in ~/x: $doc"
else fail "2: doctor in ~/x: ${doc:-no agent line} (want this folder is \"x\", its folder agent), or a per-agent key file or the sign-in records changed"; fi

remove_all
tmux kill-session -t "$T" 2>/dev/null
((FAILS)) && { say "RESULT: FAIL ($FAILS)"; exit 1; }
say "RESULT: PASS"
