#!/usr/bin/env bash
# e2e-uninstall.sh (XLI-511, owner 11-30: "if someone wants to delete datastash we should just delete all of it" ... "and
# if they say yes it's all gone"): the uninstall's typed YES, for real, in interactive Claude Code sessions on throwaway
# HOMEs against prod (https://getdatastash.com), the same way test/e2e-real.sh runs (its helpers, copied). Run it when the
# uninstall code changes; test/e2e-real.sh (every release) covers the typed "no" and "datastash remove NAME" and never
# deletes an account.
#
# Everything here is on its OWN throwaway test account (E2E_DELETE_ACCOUNT, default "uninstall-<run>", made by the
# selftest sign-in; never the shared one), except the last step's fresh install:
#   X   computer X signs in (its folder agent "<FOLDER>"), gets a second agent "two-<run>" (another folder's first session)
#       and a row in a tab; computer X2 signs in to the same account. XLI-556 (1.0.97): one sign-in per computer, no
#       per-agent key files; each folder is one agent on it, made by datastash on first use; two computers sharing a
#       folder name are listed as "<FOLDER> · e2e-laptop-x" and "<FOLDER> · e2e-laptop-x2", never "-2".
#   P   a piped yes does nothing: a headless "claude -p /datastash:uninstall", then "yes" piped into "claude -p
#       --continue" in the same folder: the account still lists all three agents, X keeps its email sign-in and computer
#       sign-in (still no per-agent key file) and the plugin, and no run reached datastash.
#   K   on X: "/datastash:uninstall" shows the owner's question word for word; the typed "yes"; the session is killed in
#       the middle (a `claude` stand-in on that session's PATH holds the plugin step, so the kill lands after the delete
#       on datastash and before the plugin goes); the run log says it stopped there and "datastash doctor" names the step.
#   RS  a fresh session's "/datastash:uninstall" names the stopped step before the question; "yes" finishes it: "Done.
#       Everything in datastash is deleted: ... This computer is signed out and the datastash plugin is uninstalled."
#       Then: the plugin is gone from X, so is its datastash setup (the plugin's own code finds no datastash folder and
#       no sign-in, and doctor says this computer is not signed in), the run log says done (its secret gone); X2's login
#       no longer reads the account, nor does the harness's own read-back sign-in (the account is deleted, every
#       computer signed out).
#   F   a fresh install on the same HOME afterwards works: the plugin installed again, "/datastash:install <email>" and
#       the code (the SHARED test account E2E_ACCOUNT, since a deleted selftest account can't be signed in to again):
#       "datastash: Done.", no per-agent key file, the sign-in records and the folder's agent on the server; then this
#       run's agents go with a typed "datastash remove NAME" each, typed from one cleanup folder "e2e-cleanup" (as
#       test/e2e-real.sh Z): none of this run's agents may be left on the shared account (only this run's cleanup agent).
# This script names none of the plugin's own files or folders: every local fact (the sign-in records, per-agent key
# files, code requests, the self-update mark, the uninstall's run log, whether the datastash folder is there) is read or
# written by the plugin's own code (its own path names), or by its own commands (status, doctor).
# Each run uses up one selftest label: the server keeps at most 10 selftest accounts and a deleted one is never made
# again (x-live src/auth/selftest-oauth.ts), until the server recycles them. Codes: 3 (X, X2, F).
# A permission dialog is answered as in test/e2e-real.sh. Every line printed passes a mask: no 6-digit code and no test
# email reaches the log. Inputs and options: as test/e2e-real.sh (E2E_CANDIDATE, E2E_TAG, E2E_ACCOUNT, E2E_MODEL, E2E_LOG,
# E2E_KEEP), plus E2E_DELETE_ACCOUNT. Exit 0 PASS, 1 FAIL, 2 can't run here.
set -uo pipefail
# XLI-956: the uninstall no longer deletes anything (no account delete, run log or resume); this script still tests the
# XLI-511 flow, so it refuses to run until it is rewritten for the narrow uninstall (test/test_xli956_narrow.py covers it).
echo "CAN'T RUN: e2e-uninstall.sh tests the old delete-everything uninstall (XLI-511), which XLI-956 replaced"; exit 2
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/e2e_start_watch.sh"  # start_session, start_wait (XLI-693)
# XLI-669 fix 2: every direct call of the plugin runs through e2e_fresh.py, as a person's own terminal (no Claude Code
# process above it, even when this e2e runs under an agent's Claude Code); it must be able to do that here
python3 -I "$HERE/e2e_fresh.py" true || { echo "CAN'T RUN: the e2e calls can't be run without a Claude Code process above them"; exit 2; }
REPO="$(cd "$HERE/.." && pwd)"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
CODE_LEDGER="${E2E_CODE_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/email-codes}"
CODES_NEEDED=4
DEL_ACCOUNT="${E2E_DELETE_ACCOUNT:-}"
RS="r$(date -u +%m%d%H%M)"
FOLDER="e2eapp-$RS"
# XLI-556: one agent per folder on the computer's sign-in; two computers sharing a folder name are labelled "FOLDER · COMPUTER"
LX="$FOLDER · e2e-laptop-x" LX2="$FOLDER · e2e-laptop-x2"
[[ -n "$DEL_ACCOUNT" ]] || DEL_ACCOUNT="uninstall-$RS"
[[ "$DEL_ACCOUNT" =~ ^[a-z0-9-]{1,32}$ ]] || { echo "CAN'T RUN: E2E_DELETE_ACCOUNT is a-z, 0-9 and -, at most 32 characters"; exit 2; }
[[ "$DEL_ACCOUNT" != "$ACCOUNT" && "$DEL_ACCOUNT" != plugin-e2e ]] \
  || { echo "CAN'T RUN: E2E_DELETE_ACCOUNT must be a throwaway label, never the shared test account ($ACCOUNT): the uninstall's yes deletes it"; exit 2; }
UNINSTALL_Q="Do you want to delete everything for all of your agents? If you just want to remove an agent, type dds remove [agent name]"
# the same words with the command in quotes: on a plain-text screen (a hook's message) the bold shows as quotes (ruling 11-30)
UNINSTALL_QQ='Do you want to delete everything for all of your agents? If you just want to remove an agent, type "dds remove [agent name]"'
XPATH=""
RUN="dsunin-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-uninstall.XXXXXX")"
stop_run_listeners() {  # XLI-606: stop only THIS run's own inbox listeners (python3 .../scripts/datastash listen under this run's unique "$WORK/"), before any remove: a running listener makes its folder an agent again after "dds remove"
  pkill -f "$WORK/.*scripts/datastash listen" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/.*scripts/datastash listen" 2>/dev/null
}
FAILS=0 T="" N=0 CLEANED=0 SIGNED=""
RESULTS=()

E2E_LOG="${E2E_LOG:-$REAL_HOME/x/ops/proofs/plugin-e2e-uninstall-$(date -u +%Y%m%d-%H%M%SZ)-$$.log}"
mkdir -p "$(dirname "$E2E_LOG")" && touch "$E2E_LOG" || { echo "CAN'T RUN: the log $E2E_LOG can't be written"; exit 2; }
# every line the run prints passes this mask first: no 6-digit code and no test email ever reaches the log
exec > >(sed -uE "s/(sync[[:space:]]+)[0-9]{6}([^0-9]|\$)/\\1<code>\\2/g; s/selftest-oauth-[A-Za-z0-9._-]*@example\\.invalid/<test email>/g" | tee -a "$E2E_LOG") 2>&1

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; RESULTS+=("PASS  $*"); }
fail() { say "FAIL $*"; RESULTS+=("FAIL  $*"); FAILS=$((FAILS + 1)); }

drop_run_notes() {  # drop_run_notes TAG: cleanup, best effort: this run's agents' notes tabs leave the shared account's
  # Agent workbook (test/e2e_server.py drop-notes, the person's own delete), so the workbook's 200-tab cap is never reached
  local tf="$WORK/notes-drop-token.json" out
  [[ -r "$SECRET_FILE" ]] || return 0
  out="$(E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" signin 2>&1 \
    && E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" drop-notes "$1" 2>&1)"
  say "cleanup: $(printf '%s' "$out" | tail -n 1)"
}
cleanup() {
  local s
  trap - EXIT
  ((CLEANED)) || say "note: the fresh install's agent \"$FOLDER\" may be left on the shared test account \"$ACCOUNT\" (the run stopped early); remove it with a typed datastash remove $FOLDER"
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  [[ -n "$RS" ]] && { drop_run_notes "$RS" || true; }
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
  git -C "$REPO" ls-remote --exit-code --tags "$(git -C "$REPO" remote | head -n 1)" "refs/tags/$E2E_TAG" >/dev/null \
    || { echo "CAN'T RUN: tag $E2E_TAG is not pushed (self-update reads the release repo's tags; push the tag, not the pin)"; exit 2; }
  TARGET_REF="$E2E_TAG" FROM=local
else
  TARGET_REF="$PUBLISHED_REF" TARGET_SHA="$(tag_sha "$PUBLISHED_REF")" FROM=published
fi
TARGET_VERSION="$(version_at "$TARGET_SHA")"
# the target's own datastash script, copied once: the harness reads and writes the plugin's local facts through its code
# (its own path names), also on a computer the plugin was uninstalled from
copy_target() {  # copy_target <sha> <dir> (XLI-872): the target's whole program, laid out as its loader reads it: the main
  # script as <dir>/datastash and, when the target has scripts/parts/MANIFEST, that MANIFEST and every part it lists (the
  # loader's name rule) in <dir>/parts; nothing else. Any error stops the run.
  local sha="$1" dir="$2" src="plugins/datastash/scripts" names n
  mkdir -p "$dir" && git -C "$REPO" show "$sha:$src/datastash" > "$dir/datastash" || { echo "CAN'T RUN: no datastash script at $sha"; exit 2; }
  git -C "$REPO" cat-file -e "$sha:$src/parts/MANIFEST" 2>/dev/null || return 0
  mkdir -p "$dir/parts" && git -C "$REPO" show "$sha:$src/parts/MANIFEST" > "$dir/parts/MANIFEST" \
    || { echo "CAN'T RUN: parts/MANIFEST at $sha can't be copied"; exit 2; }
  names="$(python3 -I -c 'import re, sys
names = []
for x in open(sys.argv[1], encoding="utf-8").read().splitlines():
    x = x.strip()
    if x and not x.startswith("#"):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", x) or x in names:
            sys.exit("bad part name %r" % x)
        names.append(x)
print("\n".join(names))' "$dir/parts/MANIFEST")" || { echo "CAN'T RUN: a bad parts/MANIFEST at $sha"; exit 2; }
  for n in $names; do
    git -C "$REPO" show "$sha:$src/parts/$n.py" > "$dir/parts/$n.py" || { echo "CAN'T RUN: part $n is listed in parts/MANIFEST but missing at $sha"; exit 2; }
  done
}
PLUGIN_COPY="$WORK/plugin-target/datastash"
copy_target "$TARGET_SHA" "$WORK/plugin-target"
say "target: $TARGET_REF at ${TARGET_SHA:0:7} (plugin $TARGET_VERSION), installed from $([[ $FROM == published ]] && echo "the published marketplace $MARKET" || echo "a local catalog pinned to it")"
say "run: folder ~/code/$FOLDER; the delete on the throwaway test account \"$DEL_ACCOUNT\" (deleted by the run; uses up one of the server's selftest labels); the fresh install after it on the shared test account \"$ACCOUNT\""

# --- the code ledger: this harness's own code requests of the last hour, for the log line only (no wait).
codes_last_hour() {
  python3 -I -c 'import sys, time
n = time.time()
try:
    print(" ".join(l.strip() for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < 3600))
except OSError:
    print("")' "$CODE_LEDGER"
}
say "codes: $CODES_NEEDED needed; $(codes_last_hour | wc -w) asked by this harness in the last hour (no wait: the per-email limit is off on the server)"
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
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }  # the pane as one line, markdown stars dropped
screen() { tmux capture-pane -t "$T" -p -J 2>/dev/null; }
# Claude Code puts a line a hook blocked back in the input box: clear it first, as a person would
type_line() { tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" -l -- "$1"; sleep 0.7; tmux send-keys -t "$T" Enter; }
mask() { sed -E "s/$EMAIL/<test email>/g; s/(sync[[:space:]]+)[0-9]{6}([^0-9]|\$)/\\1<code>\\2/g"; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-14}" | mask | sed 's/^/    | /'; }
type_code() {  # type_code <code>: "datastash sync " typed, the code pasted from a tmux buffer (never on a command line)
  tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" -l -- "datastash sync "; sleep 0.3
  printf '%s' "$1" | tmux load-buffer -b "$RUN-code" -; tmux paste-buffer -d -b "$RUN-code" -t "$T"; sleep 0.7
  tmux send-keys -t "$T" Enter
}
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
dialog() {  # a permission dialog on screen: Yes only when the dialog itself names a datastash connector tool; any other
  # tool (Bash, Write, ... even a Bash "datastash ..." command: no step here expects the agent to run one) is refused
  screen | grep -qE "Do you want to proceed|❯ 1\. Yes" || return 0
  local box; box="$(screen | grep -v '^[[:space:]]*$' | tail -n 20 | grep -vF "Using only the datastash")"
  if grep -qE "plugin:datastash:datastash - [a-z_]+|mcp__plugin_datastash_datastash__[a-z_]+" <<<"$box" && ! grep -qE "Bash command|Bash\(|Write\(|Edit\(" <<<"$box"; then
    tmux send-keys -t "$T" Enter; say "a datastash connector permission dialog: answered Yes"
  elif grep -qE "ask again for: datastash status-set \*" <<<"$box" && grep -qE "^[[:space:]│]*printf '%s' '\{" <<<"$box"; then
    # the skill's own status line (printf '<json>' | datastash status-set -), as Claude Code itself parsed the command
    tmux send-keys -t "$T" Enter; say "the agent's own datastash status-set (the skill's status line): answered Yes"
  else say "a permission dialog for a tool outside the datastash connector, refused:"; show_tail 10; tmux send-keys -t "$T" Escape; fail "${STEP:-?}: the agent asked for a tool outside the datastash connector"; fi
  sleep 1
}
seen() { pane | tr -s ' \t\n' ' ' | grep -oF -- "$1" | wc -l; }
after_typed() {  # what the person sees after a typed line: every line from the typed one to the prompt box
  pane | awk -v t="$1" 'index($0, t) { buf=""; on=1 } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | grep -v '^[[:space:]]*$' | grep -vE '^[─━ ]+$|for shortcuts|shift\+tab|^ *❯ *$' | head -n 25 | mask | sed 's/^/    > /'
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

home_py() {  # home_py <HOME> <python expression over m>: a value from the target plugin's own code (the copied script, so
  # it works with the plugin uninstalled too) on that HOME, by its own path names; nothing else is run
  (cd "$WORK" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$1" python3 -I - "$PLUGIN_COPY" "$2" 2>/dev/null <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))
PY
  ) | tail -n 1
}
home_ds() {  # home_ds <HOME> <folder> ARGS...: the target's datastash command (the copied script) in that folder on that HOME
  local h="$1" d="$2"; shift 2
  (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" CLAUDE_PROJECT_DIR="$d" timeout 120 python3 "$PLUGIN_COPY" "$@" 2>&1)
}
installed() {  # installed <HOME> version|path: the installed datastash copy, from Claude Code's own list
  python3 -I -c 'import json,sys
d = json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]
e = d[-1] if isinstance(d, list) else d
print(e.get("version" if sys.argv[2] == "version" else "installPath", ""))' "$1/.claude/plugins/installed_plugins.json" "$2" 2>/dev/null
}
hold_self_update() {  # hold_self_update <HOME>: this hour's check counts as done (the plugin's own self-update mark), so the
  # copy under test stays as it is
  home_py "$1" 'm.os.makedirs(m.STATE, exist_ok=True) or open(m.SELF_UPDATE_FILE, "w").write(m.json.dumps({"checked_at": int(m.time.time()), "result": "current"}) + "\n")' >/dev/null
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
start() {  # start <id> [folder]: a fresh interactive session in that computer's folder (or another trusted folder)
  local id="$1" h d u c
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  [[ -n "${2:-}" ]] && d="$2"
  N=$((N + 1)); T="$RUN-$N"
  # XLI-693: the start is recorded under $WORK/start-$N.* (time, exit status, output); a session that does not start
  # says why in one line ("CLI did not start: exit N" or "CLI alive, no prompt after 60s"); the check still fails
  start_session "$T" "$d" "$WORK/start-$N" \
    "env -i PATH='${XPATH:+$XPATH:}$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  start_wait "$T" "$WORK/start-$N" 60 'for shortcuts|shift\+tab' || { fail "$id: session $N did not start"; show_tail; return 1; }
  sleep 12
}
stop() { type_line "/exit"; local i; for ((i = 0; i < 15; i++)); do tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; tmux kill-session -t "$T" 2>/dev/null; }
codes_asked() {  # codes_asked <HOME>: the plugin's own code-request records on that computer (its state folder), counted
  home_py "$1" 'len([n for n in (m.os.listdir(m.STATE) if m.os.path.isdir(m.STATE) else []) if n.startswith("email-code-") and n.endswith(".json")])'
}
email_signed() {  # email_signed <HOME>: the plugin's own record that this computer's sign-in came from the emailed code
  [[ "$(home_py "$1" 'm.os.path.exists(m.EMAIL_LOGIN_FILE)')" == True ]]
}
ds() {  # ds <id> ARGS...: the installed plugin's datastash command, as that computer's agent session runs it
  local id="$1" h d u c; shift
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" python3 "$(installed "$h" path)/scripts/datastash" "$@")
}
workbook_of() {  # workbook_of <id>: the folder agent's workbook: ledger_workbook_list's agent_workbook, as the plugin's own
  # computer_workbook reads it on the computer's sign-in with this folder (never `datastash status`: it lists keyed agents only)
  ds_py "$1" 'm.computer_workbook(m.ComputerCall(m.os.environ["CLAUDE_PROJECT_DIR"], None))' 2>/dev/null | grep -oE '^[0-9a-f-]{36}$' | tail -n 1
}
ds_py() {  # ds_py <id> <python expression over m>: a value from that computer's installed plugin, with its HOME
  local id="$1" h d u c; eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" \
    python3 -I - "$(installed "$h" path)/scripts/datastash" "$2" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))
PY
  )
}
account_names() {  # account_names <id>: the names on the test account's agent list, read from the server with that
  # computer's own datastash login (the list the typed uninstall uses); nothing printed when it can't be read
  ds_py "$1" 'm.json.dumps(sorted(a["name"] for a in m._login_list()["agents"]))' 2>/dev/null | tail -n 1 | grep -E '^\['
}
on_account() { account_names "$1" | python3 -I -c 'import json,sys; sys.exit(0 if sys.argv[1] in json.load(sys.stdin) else 1)' "$2"; }
key_files() {  # key_files <id>: the per-agent key files' names on that computer, read by the plugin's own code ("[]": none)
  ds_py "$1" 'm.json.dumps(sorted(n for n in (m.os.listdir(m.CONF) if m.os.path.isdir(m.CONF) else []) if m.re.fullmatch(r"agent-.+[.]key", n)))' 2>/dev/null | tail -n 1
}
folder_label() {  # folder_label <id>: the name the plugin's own status line shows for this folder's agent (its agent_label, XLI-1096: the folder-identity label, else the basename)
  local l; l="$(ds_py "$1" 'm.agent_label(m.folder_agent_here(m.os.environ["CLAUDE_PROJECT_DIR"]))' 2>/dev/null | tail -n 1)"
  [[ -n "$l" ]] && printf '%s' "$l" || basename "$(eval "echo \$D_$1")"
}
signin_kept() {  # signin_kept <id>: XLI-556, in the plugin's own words (as test/e2e-real.sh): no per-agent key on this
  # computer ("datastash status": only this folder's own line, its folder agent with no key of its own (XLI-624), and no
  # per-agent key file); signed in, and this
  # folder is its folder agent on the computer's sign-in ("datastash doctor"); the email sign-in and the computer sign-in
  # recorded (the plugin's own records, read by its own code)
  local st doc
  st="$(ds "$1" status 2>&1)"; doc="$(ds "$1" doctor 2>&1)"
  python3 -I -c 'import re, sys
lines = [l for l in sys.stdin.read().splitlines() if l.strip()]
want = "^\"" + re.escape(sys.argv[1]) + "\": workbook [^;]+; this folder.s agent on this computer.s sign-in \\(no key of its own\\); "
sys.exit(0 if len(lines) == 1 and re.match(want, lines[0]) else 1)' "$(folder_label "$1")" <<<"$st" || { say "  status: $(head -n 2 <<<"$st" | tr '\n' ' ')"; return 1; }
  [[ "$(key_files "$1")" == "[]" ]] || { say "  per-agent key files: $(key_files "$1")"; return 1; }
  grep -q "^ok: sign-in: this computer is signed in" <<<"$doc" && grep -qE "^ok: agent: .*its folder agent on this computer's sign-in" <<<"$doc" \
    || { grep -E "^[a-z]+: (sign-in|agent):" <<<"$doc" | sed 's/^/    | /'; return 1; }
  [[ "$(ds_py "$1" 'm.os.path.exists(m.EMAIL_LOGIN_FILE) and m.computer_cred()' 2>/dev/null | tail -n 1)" == True ]]
}
run_names() {  # run_names <id>: this run's agents on the shared account (the plain names and their " · COMPUTER" labels)
  account_names "$1" | python3 -I -c 'import json,sys
mine = set(sys.argv[1:])
for n in json.load(sys.stdin):
    if n in mine or n.split(" · ", 1)[0] in mine:
        print(n)' "$FOLDER" "$FOLDER-2" "two-$RS"
}
tab_tools() {  # tab_tools <HOME> <tab>: the tools whose call named that tab, from the sessions' own transcripts
  python3 -I - "$1/.claude/projects" "$2" <<'PY'
import json, os, sys
names = set()
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if not f.endswith(".jsonl"):
            continue
        for line in open(os.path.join(root, f), errors="replace"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content") if isinstance(e, dict) else None
            for x in c if isinstance(c, list) else []:
                if isinstance(x, dict) and x.get("type") == "tool_use" and sys.argv[2] in json.dumps(x.get("input")):
                    cmd = str((x.get("input") or {}).get("command", "")) if x.get("name") == "Bash" else ""
                    if cmd and "datastash status-set" in cmd and " api " not in cmd:
                        continue  # the skill's own status line may name the tab; it writes no row
                    names.add(x.get("name", "?"))
print(" ".join(sorted(names)))
PY
}
GAPS=0
known_gap() {  # known_gap <card> <text>: a product gap a card is open for: reported, not failed, until E2E_GAP_<card>=hard
  local var="E2E_GAP_${1//-/_}"
  if [[ "${!var:-}" == hard ]]; then fail "$2"; else say "KNOWN GAP $1: $2"; RESULTS+=("GAP   $1: $2"); GAPS=$((GAPS + 1)); fi
}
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
  if wait_until 'flat | grep -qF "Check your email for a 6-digit code. Then type just the code here."' 60; then pass "$tag: shown \"Check your email for a 6-digit code. Then type just the code here.\""
  else fail "$tag: the check-your-email line is not shown"; show_tail; fi
  pane | grep -qF "Asking datastash for a code." && pass "$tag: shown \"Asking datastash for a code.\" first (XLI-488)" \
    || fail "$tag: the \"Asking datastash for a code.\" line is not shown"
  idle; say "$tag: what the person sees:"; after_typed "$first"
  if pane | grep -qF "datastash did not answer"; then fail "$tag: the stray \"datastash did not answer\" line is shown (XLI-488)"
  else pass "$tag: no \"datastash did not answer\" line after the code request (XLI-488)"; fi
  if pane | grep -qiE "slow_down|too many codes|too many sign-in codes"; then fail "$tag: datastash refused the code (a sign-in code limit: per email if LEDGER_SIGNIN_PER_EMAIL_LIMIT is on, else per computer or network)"; return 1; fi
  local code; code="$(selftest_code)"
  [[ -n "$code" ]] || { fail "$tag: the selftest door gave no code"; return 1; }
  type_code "$code"; code=""
  if wait_until "email_signed '$h'" 120; then pass "$tag: the code signed this computer in"; SIGNED="$SIGNED $id"
  else fail "$tag: not signed in after the code"; show_tail; return 1; fi
  wait_until 'pane | grep -qF "says: datastash: Signed in. Nothing more to do."' 90 && pass "$tag: shown \"datastash: Signed in. Nothing more to do.\"" || { fail "$tag: \"Signed in. Nothing more to do.\" not shown"; show_tail; }
  idle; sleep 3
  say "$tag: what the person sees after typing datastash sync <code>:"; after_typed "datastash sync "
  if pane | grep -E "says:|^[[:space:]]*●" | grep -qiE "/mcp|Authenticate|what name|which name|name for"; then
    fail "$tag: a line sends the person to /mcp or Authenticate, or asks for a name"; pane | grep -E "says:|^[[:space:]]*●" | grep -iE "/mcp|Authenticate|name" | sed 's/^/    | /'
  else pass "$tag: no line asks for /mcp, Authenticate or a name"; fi
}

trust_folder() {  # trust_folder <HOME> <dir>: a repo folder Claude Code trusts, as a person's first "Yes" does
  mkdir -p "$2" && git -C "$2" init -q
  python3 -I - "$1/.claude.json" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d.setdefault("projects", {})[sys.argv[2]] = {"hasTrustDialogAccepted": True}
json.dump(d, open(sys.argv[1], "w"))
PY
}
removed_line() {  # removed_line <name> <seconds>: the plugin's "NAME is removed from datastash." is on screen
  wait_until "flat | tr -d '*' | grep -qF -e '$1 is removed from datastash.' -e '\"$1\" is removed from datastash.'" "$2"
}
x_server() {  # x_server ARGS...: test/e2e_server.py on X's throwaway account (its own read-back sign-in, token in the run)
  E2E_ACCOUNT="$DEL_ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$WORK/x-server-token.json" \
    python3 -I "$HERE/e2e_server.py" "$@"
}
x_log() {  # x_log <HOME>: the uninstall run log's state, server mark, last step and its result, and whether a secret is
  # kept ("state server step result secret"); never the secret itself. The log's place is the plugin's own (its code says)
  local p; p="$(home_py "$1" 'm.uninstall_log_path()')"
  python3 -I -c 'import json,sys
try:
    r = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    print("none"); sys.exit()
st = [s for s in r.get("steps") or [] if isinstance(s, dict)]
last = st[-1] if st else {}
print(r.get("state"), r.get("server") or "-", last.get("step") or "-", last.get("result") or "none", "secret" if r.get("secret") else "nosecret")' "$p"
}
step_X() {
  STEP=X
  say "===== X: the uninstall on its own throwaway test account \"$DEL_ACCOUNT\": computers X and X2; a piped yes; the typed yes; the session killed mid-uninstall; the rerun finishes; everything gone"
  # the throwaway account is made by the selftest sign-in (the email-code door only finds an account, never makes one)
  x_server signin || { fail "X: the throwaway test account \"$DEL_ACCOUNT\" could not be made (the reason is on the line above)"; return 1; }
  local acct="$ACCOUNT" email="$EMAIL" rc
  ACCOUNT="$DEL_ACCOUNT" EMAIL="selftest-oauth-$DEL_ACCOUNT@example.invalid"
  x_run; rc=$?
  ACCOUNT="$acct" EMAIL="$email" XPATH=""
  return $rc
}
x_run() {
  local two="two-$RS" names wb out st x
  make_computer X tester-x "e2e-laptop-x" "$TARGET_CATALOG" || return 1
  make_computer X2 tester-x2 "e2e-laptop-x2" "$TARGET_CATALOG" || return 1
  [[ "$FROM" == local ]] && { hold_self_update "$H_X"; hold_self_update "$H_X2"; }
  start X || return 1
  signin_typed X "X install+email" || { stop; return 1; }
  stop
  trust_folder "$H_X" "$H_X/code/$two"
  start X "$H_X/code/$two" || return 1
  # XLI-556: the folder's agent is made on its first call, with no key file: the server lists it after that first session
  wait_until "on_account X '$two'" 90 && [[ "$(key_files X)" == "[]" ]] \
    && pass "X: a second agent \"$two\" on computer X (the server lists it; no per-agent key file)" \
    || fail "X: the server does not list a second agent \"$two\" (or a per-agent key file was made) on computer X"
  idle; stop
  start X2 || return 1
  signin_typed X2 "X2 install+email" || { stop; return 1; }
  stop
  # X and X2 are on X's own account: the shared account's cleanup (Z) never touches them
  x=""; for st in $SIGNED; do [[ "$st" == X || "$st" == X2 ]] || x="$x $st"; done; SIGNED="$x"
  wb="$(workbook_of X)"
  out="$(printf '{"workbook_id": "%s", "tab": "%s", "row": {"key": "x-1", "note": "delete-me"}}' "$wb" "x$RS" | ds X api POST /api/v1/agent/rows - 2>&1)"
  grep -qE '"inserted": ?1' <<<"$out" && pass "X: a row saved to a tab on the throwaway account" || fail "X: the row was not saved"
  names="$(account_names X)"; say "X: the throwaway account's agents: ${names:-could not be read}"
  on_account X "$LX" && on_account X "$two" && on_account X "$LX2" \
    && pass "X: the throwaway account lists X's two agents and X2's (\"$LX\", \"$two\", \"$LX2\")" \
    || fail "X: the throwaway account does not list all three agents (\"$LX\", \"$two\", \"$LX2\")"

  # P: a piped yes does nothing (a headless run, not the person's own typed line)
  STEP=X-piped; local before hd="$D_X"
  before="$(account_names X)"
  hl() { (cd "$hd" && env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H_X" USER="$U_X" LOGNAME="$U_X" \
    DATASTASH_DEVICE_NAME="$C_X" LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false E2E_CLAUDE_ENV_FILE="$CLAUDE_ENV" \
    timeout 300 "$WORK/launch.sh" "$CLAUDE_BIN" "$@" 2>&1 | mask | tail -n 6 | sed 's/^/    | /'); }
  say "X: headless \"claude -p /datastash:uninstall\", then \"yes\" piped into \"claude -p --continue\":"
  hl -p "/datastash:uninstall" </dev/null
  printf 'yes\n' | hl -p --continue
  sleep 5
  st="$(x_log "$H_X")"; say "X: the run log after the piped yes: $st"
  [[ "$st" == none || "$st" != *" deleted "* ]] && pass "X: the piped yes reached nothing on datastash (run log: $st)" || fail "X: the piped yes started a delete: $st"
  [[ -n "$before" && "$(account_names X)" == "$before" ]] && pass "X: after the piped yes the account still lists the same agents" \
    || fail "X: the account's agents changed after the piped yes (before: ${before:-could not be read})"
  signin_kept X && [[ -n "$(installed "$H_X" version)" ]] \
    && pass "X: after the piped yes X keeps its email sign-in and computer sign-in (no per-agent key files) and the plugin" \
    || fail "X: the piped yes took the sign-in records or the plugin (or a per-agent key file appeared)"

  # the typed yes, with a `claude` stand-in on this session's PATH that holds the plugin step (Claude Code's own
  # "claude plugin uninstall"), so the session is killed after the delete on datastash and before the plugin goes
  mkdir -p "$WORK/shim"
  cat > "$WORK/shim/claude" <<SHIM
#!/usr/bin/env bash
if [[ "\${1:-} \${2:-}" == "plugin uninstall" ]]; then : > "$WORK/shim/reached"; sleep 600; exit 1; fi
exec "$CLAUDE_BIN" "\$@"
SHIM
  chmod 700 "$WORK/shim/claude"
  STEP=X-kill; XPATH="$WORK/shim"
  start X || { XPATH=""; return 1; }
  XPATH=""
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF -e "$UNINSTALL_Q" -e "$UNINSTALL_QQ"' 90; then pass "X: \"/datastash:uninstall\" shows the owner's question, word for word"
  else fail "X: \"/datastash:uninstall\" did not show the owner's question"; show_tail; stop; return 1; fi
  idle; type_line "yes"
  if wait_until "[[ -e $WORK/shim/reached ]]" 300; then pass "X: the typed yes ran up to the plugin step (\"claude plugin uninstall\", held here)"
  else fail "X: the typed yes never reached the plugin step"; show_tail; stop; return 1; fi
  say "X: what the person saw before the kill:"; after_typed "/datastash:uninstall" | tail -n 10
  tmux kill-session -t "$T" 2>/dev/null; pkill -f "$H_X/" 2>/dev/null; pkill -f "$WORK/shim/" 2>/dev/null
  sleep 2; pkill -9 -f "$H_X/" 2>/dev/null; pkill -9 -f "$WORK/shim/" 2>/dev/null
  say "X: the session is killed in the middle of the uninstall"
  st="$(x_log "$H_X")"; say "X: the run log after the kill: $st"
  [[ "$st" == "running deleted plugin_remove none "* ]] \
    && pass "X: the run log says the delete on datastash is done and the run stopped at the plugin step" \
    || fail "X: the run log after the kill is not \"running, deleted, stopped at plugin_remove\": $st"
  out="$(ds X doctor 2>&1)"
  grep -F "uninstall:" <<<"$out" | sed 's/^/    | /' | head -n 3
  grep -qF "stopped while uninstalling the plugin" <<<"$out" && pass "X: datastash doctor names the step the uninstall stopped at" \
    || fail "X: datastash doctor does not name the stopped step"

  # the rerun finishes it
  STEP=X-resume
  start X || return 1
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF "An uninstall stopped while uninstalling the plugin."' 90 && flat | grep -qF -e "$UNINSTALL_Q" -e "$UNINSTALL_QQ"; then
    pass "X: the rerun's \"/datastash:uninstall\" names the stopped step, then asks the owner's question"
  else fail "X: the rerun's \"/datastash:uninstall\" did not name the stopped step before the question"; show_tail; fi
  idle; type_line "yes"
  if wait_until 'flat | grep -qF "Everything in datastash is deleted"' 300; then
    pass "X: the rerun's yes finishes: \"Done. Everything in datastash is deleted: ...\""
    flat | grep -qF "This computer is signed out and the datastash plugin is uninstalled." \
      && pass "X: \"This computer is signed out and the datastash plugin is uninstalled.\"" || fail "X: the signed-out and uninstalled line is not shown"
  else fail "X: the rerun's yes did not say everything is deleted"; show_tail; fi
  idle; say "X: what the person sees:"; after_typed "/datastash:uninstall" | tail -n 10
  stop; sleep 3
  [[ -z "$(installed "$H_X" version)" ]] && pass "X: the datastash plugin is uninstalled from computer X" || fail "X: the plugin is still installed on X ($(installed "$H_X" version))"
  # no datastash setup left: the plugin's own code finds no datastash folder (sign-in and agents' records) and no sign-in
  # (read before doctor runs: doctor itself writes a fresh setup state)
  [[ "$(home_py "$H_X" 'm.os.path.exists(m.CONF)')" == False && "$(home_py "$H_X" 'm.signed_in()')" == False ]] \
    && pass "X: the local datastash setup is gone: no datastash folder (sign-in and agents' records) and no sign-in, by the plugin's own code" \
    || fail "X: the local datastash setup is still there (folder: $(home_py "$H_X" 'm.os.path.exists(m.CONF)'), signed in: $(home_py "$H_X" 'm.signed_in()'))"
  out="$(home_ds "$H_X" "$D_X" doctor)"
  if ! grep -q "^ok: sign-in:" <<<"$out" && grep -qF "computer not signed in" <<<"$out"; then
    pass "X: datastash doctor (the target's own) says this computer is not signed in"
  else fail "X: datastash doctor after the uninstall:"; grep -E "sign-in|not signed in" <<<"$out" | head -n 3 | sed 's/^/    | /'; fi
  st="$(x_log "$H_X")"; say "X: the run log at the end: $st"
  [[ "$st" == "done deleted "*" nosecret" ]] && pass "X: the run log says done, and its secret is gone" || fail "X: the run log at the end: $st"
  names="$(account_names X2)"
  [[ -z "$names" ]] && pass "X: computer X2's login no longer reads the account (every computer signed out)" \
    || fail "X: computer X2's login still reads the account: $names"
  if out="$(x_server agents 2>&1)"; then fail "X: the harness's own read-back sign-in still reads the account: $out"
  else pass "X: the throwaway account no longer answers the harness's read-back sign-in ($(tail -n 1 <<<"$out" | cut -c1-120))"; fi
}

step_F() {  # a fresh install on the same HOME after the uninstall, on the shared test account; its agent goes after
  STEP=F
  say "===== F: a fresh install on computer X's HOME after the uninstall (the shared test account \"$ACCOUNT\")"
  [[ -n "${H_X:-}" && -z "$(installed "$H_X" version)" ]] || { fail "F: computer X is not in its after-uninstall state"; return 1; }
  local E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H_X")
  # XLI-748: each command's output and exit code are kept, so a failed install says why
  local out rc v
  out="$("${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$TARGET_CATALOG" 2>&1)" && rc=0 || rc=$?
  (( rc == 0 )) || say "F: marketplace add exit $rc: $(tail -n 3 <<<"$out" | tr '\n' ' ')"
  out="$("${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user 2>&1)" && rc=0 || rc=$?
  v="$(installed "$H_X" version)"
  if (( rc == 0 )) && [[ "$v" == "$TARGET_VERSION" ]]; then
    pass "F: the plugin installs again on the same HOME ($TARGET_VERSION)"
  else fail "F: the plugin did not install again on the same HOME (install exit $rc, installed: ${v:-none}): $(tail -n 5 <<<"$out" | tr '\n' ' ' | cut -c1-300)"; return 1; fi
  [[ "$FROM" == local ]] && hold_self_update "$H_X"
  start X || return 1
  signin_typed X "F install+email" || { stop; return 1; }
  idle; stop
  # XLI-556: no per-agent key; the computer's one sign-in; this folder is its folder agent, made by datastash on first use
  signin_kept X && pass "F: no per-agent key files; the email sign-in and the computer sign-in are recorded; this folder is its folder agent" \
    || fail "F: per-agent key files here, or the sign-in records are not as wanted"
  wait_until '[[ -n "$(run_names X)" ]]' 60 && pass "F: the shared account lists the folder's agent \"$FOLDER\" ($(run_names X | tr '\n' ',' | sed 's/,$//'))" \
    || fail "F: the shared account does not list \"$FOLDER\""
  # cleanup (as test/e2e-real.sh Z, PM ruling 12-02): every remove typed from one cleanup folder "e2e-cleanup" in the run's
  # scratch dir, never from an agent's own folder (a call from a folder makes that folder's agent, so it would come back)
  local n names=() dir="$WORK/X/e2e-cleanup" form=datastash all
  stop_run_listeners
  trust_folder "$H_X" "$dir"
  start X "$dir" || return 1
  mapfile -t names < <(run_names X)
  for n in "${names[@]}"; do
    [[ -n "$n" ]] || continue
    # XLI-545: the two spellings take turns (dds remove, datastash remove): the same line either way
    [[ "$form" == datastash ]] && form=dds || form=datastash
    idle; type_line "$form remove $n"
    removed_line "$n" 120 && pass "F: cleanup: \"$form remove $n\" done" || { fail "F: cleanup: \"$form remove $n\" did not say it was done"; show_tail; }
  done
  CLEANED=1
  idle; stop
  all="$(account_names X)"; say "F: the shared account's agent list on the server after the removes: ${all:-could not be read}"
  if [[ -z "$all" ]]; then fail "F: cleanup: the account's agent list could not be read from the server"
  elif [[ -n "$(run_names X)" ]]; then fail "F: cleanup: this run's agents are still on the test account: $(run_names X | tr '\n' ',' | sed 's/,$//')"
  else pass "F: cleanup: none of this run's agents is on the test account"; fi
  # cleanup agents stay until XLI-557b (as test/e2e-real.sh); only this computer's own cleanup label is allowed
  say "F: this run's cleanup agent left (allowed, exact label only): $(python3 -I -c 'import json,sys
print(", ".join(n for n in json.load(sys.stdin) if n == "e2e-cleanup · e2e-laptop-x") or "none")' <<<"${all:-[]}")"
}

say "===== e2e-uninstall (XLI-511): plugin $TARGET_VERSION against https://getdatastash.com"
START_S=$(date +%s)
CLEANED=1
step_X && { CLEANED=0; step_F; }

say "===== summary ($(( ($(date +%s) - START_S) / 60 )) min)"
printf '  %s\n' "${RESULTS[@]}"
FIRST="$(printf '%s\n' "${RESULTS[@]}" | grep -m 1 '^FAIL' | sed 's/^FAIL  //')"
if ((FAILS)); then say "RESULT: FAIL ($FAILS failed, $(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') passed); first failure: $FIRST"; exit 1; fi
say "RESULT: PASS ($(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') checks), plugin $TARGET_VERSION$( ((GAPS)) && echo "; $GAPS KNOWN GAP (see GAP lines; not counted as FAIL)")"
