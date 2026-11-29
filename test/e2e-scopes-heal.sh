#!/usr/bin/env bash
# e2e-scopes-heal.sh (XLI-475, owner 11-29 "it must self-heal"): two copies of THIS branch's plugin, the real Claude Code,
# a throwaway HOME, no network. The release repo is a throwaway local git repo with two tags of this branch's plugin:
# vA (this branch as it is) and vB (the same, one patch version up); the only change in both builds is RELEASE_REPO, the
# local repo instead of GitHub, so self-update's own release check and pin check run unchanged.
#   1. user scope at vA, then project scope for the home folder at vB (the MS shape: the older copy is listed first).
#   2. A real session in the home folder loads the user copy vA. With self-update off (the person's choice), doctor
#      names the split as a problem: the scopes, the loaded copy, why and who can fix; no "start a new session".
#   3. Self-update back on: ONE real session start (no doctor, no person step) brings the user copy to vB by itself and
#      (XLI-500, 1.0.66) removes the project copy; the user copy stays on although both share ~/.claude/settings.json.
#   4. A fresh real session in the home folder loads vB; doctor names no version problem.
#   5. The agent line: a folder that is an agent through a link (~/dev, a link to ~/real) gets its agent line.
# Exit 0 PASS, 1 FAIL, 2 can't run here (no tmux or claude). The throwaway folder goes to ~/trash at the end.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-heal.XXXXXX")"
H="$WORK/home/sam"; CAT="$WORK/catalog"; REL="$WORK/release.git"; RUN="dsheal-$$"; FAILS=0
say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; }
fail() { say "FAIL $*"; FAILS=$((FAILS + 1)); }
cleanup() {
  tmux kill-session -t "$RUN" 2>/dev/null
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  mkdir -p "$REAL_HOME/trash"; mv "$WORK" "$REAL_HOME/trash/" 2>/dev/null
}
trap cleanup EXIT
command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }

VA="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$REPO/plugins/datastash/.claude-plugin/plugin.json")"
VB="$(python3 -I -c 'import sys; a=sys.argv[1].split("."); a[2]=str(int(a[2])+1); print(".".join(a))' "$VA")"
G=(git -c user.name=e2e -c user.email=e2e@e2e.invalid -c commit.gpgsign=false -c tag.gpgsign=false)
SRC="$WORK/src"; mkdir -p "$SRC/plugins" "$H" "$CAT/.claude-plugin"
cp -r "$REPO/plugins/datastash" "$SRC/plugins/"; cp -r "$REPO/.claude-plugin" "$SRC/"
python3 -I - "$SRC/plugins/datastash/scripts/datastash" "$REL" <<'PY'
import sys
p, rel = sys.argv[1], sys.argv[2]
s = open(p).read()
old = 'RELEASE_REPO = "https://github.com/xlsx-for-ai-dev/datastash-claude-code.git"'
assert s.count(old) == 1
open(p, "w").write(s.replace(old, f'RELEASE_REPO = "{rel}"'))
PY
(cd "$SRC" && "${G[@]}" init -q && "${G[@]}" add -A && "${G[@]}" commit -qm "vA" && "${G[@]}" tag "v$VA" \
  && sed -i "s/\"version\": \"$VA\"/\"version\": \"$VB\"/" plugins/datastash/.claude-plugin/plugin.json \
  && "${G[@]}" commit -qam "vB" && "${G[@]}" tag "v$VB" && "${G[@]}" clone -q --bare . "$REL") \
  || { echo "CAN'T RUN: could not build the local release repo"; exit 2; }
say "local release repo: v$VA and v$VB of this branch"

printf '{"hasCompletedOnboarding": true, "theme": "dark"}\n' > "$H/.claude.json"
pin() {
  python3 -I - "$REPO/.claude-plugin/marketplace.json" "$CAT/.claude-plugin/marketplace.json" "$1" \
    "$(git -C "$REL" rev-parse "$1^{commit}")" "$REL" <<'PY'
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"].update(url="file://" + sys.argv[5], ref=sys.argv[3], sha=sys.argv[4])
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
}
ENVV=(env -i "PATH=$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" "HOME=$H" USER=sam LOGNAME=sam TERM=xterm-256color
      LANG=C.UTF-8 DATASTASH_NO_NETWORK=1)
cc() { (cd "$H" && "${ENVV[@]}" "$CLAUDE_BIN" "$@" >/dev/null 2>&1); }
entries() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(" ".join(e["scope"]+"="+e["version"] for e in d["plugins"]["datastash@datastash"]))' "$H/.claude/plugins/installed_plugins.json" 2>/dev/null; }
session() {  # start a real interactive session in the home folder; wait for its session start; print the version it ran
  local f="$H/.config/datastash/state/version-seen.json" i
  mv "$f" "$WORK/seen-$RANDOM" 2>/dev/null
  tmux new-session -d -s "$RUN" -x 200 -y 50 -c "$H" "$(printf '%q ' "${ENVV[@]}" "$CLAUDE_BIN")"
  for ((i = 0; i < 40; i++)); do
    tmux capture-pane -t "$RUN" -p | grep -q "trust this folder" && { tmux send-keys -t "$RUN" Down; sleep .5; tmux send-keys -t "$RUN" Enter; }
    [[ -s "$f" ]] && break; sleep 1
  done
  sleep 2
  python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$f" 2>/dev/null || echo none
}
endsession() { tmux kill-session -t "$RUN" 2>/dev/null; sleep 1; }
ds() {  # the datastash command of the copy a session here loads (as on PATH in such a session)
  local v="$1"; shift
  (cd "${DIR:-$H}" && "${ENVV[@]}" python3 "$H/.claude/plugins/cache/datastash/datastash/$v/scripts/datastash" "$@" 2>&1 | sed "s#$H#~#g")
}
selfupdate() {  # the person's own typed choice, as the plugin saves it
  (cd "$H" && "${ENVV[@]}" python3 -I - "$H/.claude/plugins/cache/datastash/datastash/$VA/scripts/datastash" "$1" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsx", sys.argv[1])
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsx", loader))
loader.exec_module(ds)
ds.set_self_update(sys.argv[2] == "on")
PY
  )
}

# 1
pin "v$VA"; cc plugin marketplace add "$CAT"; cc plugin install datastash@datastash --scope user
pin "v$VB"; cc plugin marketplace update datastash; cc plugin install datastash@datastash --scope project
got="$(entries)"
[[ "$got" == "user=$VA project=$VB" ]] && pass "1: two scopes installed ($got)" || { fail "1: installs ($got)"; exit 1; }

# 2
selfupdate off
v="$(session)"; endsession
[[ "$v" == "$VA" ]] && pass "2: a session in the home folder loads the user copy $v, not the newer project copy" \
  || fail "2: the session loaded $v (want $VA)"
[[ "$(entries)" == "user=$VA project=$VB" ]] && pass "2: with self-update off, nothing is changed" || fail "2: $(entries)"
d="$(ds "$VA" doctor | grep -E '^[a-z]+: version')"; echo "$d" | sed 's/^/    | /'
grep -q "^problem: version: datastash is installed in 2 scopes and user $VA is older than $VB; project (~) $VB should be removed" <<<"$d" \
  && grep -q "a new session here loads $VA. Not fixed: self-update is off on this computer" <<<"$d" \
  && grep -q 'turn on self-update' <<<"$d" \
  && pass "2: doctor names the split, the copy a new session loads, why and who can fix it" || fail "2: doctor's problem line"
grep -q "Start a new session" <<<"$d" && fail "2: doctor says to start a new session (a new one loads the old copy)" \
  || pass "2: doctor does not say \"start a new session\""

# 3
selfupdate on
mv "$H/.config/datastash/state/self-update.json" "$WORK/" 2>/dev/null
v="$(session)"
for ((i = 0; i < 90; i++)); do [[ "$(entries)" == "user=$VB" ]] && break; sleep 1; done
endsession
got="$(entries)"
rec="$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("result"), [(r["scope"], r["result"]) for r in d.get("scopes") or []])' "$H/.config/datastash/state/self-update.json" 2>/dev/null)"
say "self-update record: $rec"
[[ "$v" == "$VA" && "$got" == "user=$VB" ]] \
  && pass "3: one session start (copy $v) brought the user copy to $VB and removed the project copy ($got)" \
  || fail "3: after the session start: $v / $got"
python3 -I -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["enabledPlugins"].get("datastash@datastash") is True else 1)' \
  "$H/.claude/settings.json" && pass "3: the user copy is still on in ~/.claude/settings.json" || fail "3: the user copy is off"

# 4
v="$(session)"; endsession
[[ "$v" == "$VB" ]] && pass "4: a fresh session in the home folder loads $v" || fail "4: the fresh session loaded $v"
d="$(ds "$VB" doctor | grep -E '^[a-z]+: version')"; echo "$d" | sed 's/^/    | /'
grep -q "^problem: version" <<<"$d" && fail "4: doctor still names a version problem" || pass "4: doctor names no version problem"
grep -q "a new session here loads $VB" <<<"$d" && pass "4: doctor says a new session here loads $VB" || fail "4: doctor's next-session line"

# 5
mkdir -p "$H/real" "$H/.config/datastash"; ln -s "$H/real" "$H/dev"
printf '{"name": "ms-e2e", "agent_id": "a1", "workbook_id": "11111111-2222-3333-4444-555555555555", "projects": ["%s"]}\n' \
  "$H/dev" > "$H/.config/datastash/agent-ms-e2e.json"; chmod 600 "$H/.config/datastash/agent-ms-e2e.json"
a="$(DIR="$H/dev" ds "$VB" doctor | grep -E '^[a-z]+: agent')"; echo "$a" | sed 's/^/    | /'
grep -q '^ok: agent: this folder is "ms-e2e" (its linked folder ~/dev, a link to ~/real)' <<<"$a" \
  && pass "5: a folder that is an agent through a link gets its agent line" || fail "5: the agent line"

if ((FAILS)); then say "FAIL ($FAILS)"; exit 1; fi
say "PASS"
