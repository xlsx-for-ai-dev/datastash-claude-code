#!/usr/bin/env bash
# e2e-one-copy.sh (XLI-500, owner 11-29: "your installs aren't uninstalling prior versions" ... "there is no reason to
# leave the old ones in place"): the real Claude Code, a throwaway HOME, no network. The release repo is a throwaway
# local git repo with three tags of THIS branch's plugin, relabelled: v1.0.29, v1.0.60 and vR (this branch's version);
# the only other change is RELEASE_REPO (the local repo instead of GitHub), so self-update's own release and pin checks
# run unchanged. The owner's Mac shape: a project copy in ~/ana (1.0.29), a local copy in ~/loc (1.0.29), the user copy
# 1.0.60, old cache folders and another plugin's cache folder.
#   1. Self-update off (the person's choice): one real session start changes nothing; doctor names each extra copy, why,
#      and the exact fix lines (Claude Code's own uninstall in each folder).
#   2. Self-update on: ONE real session start (no person step) leaves exactly one copy: user at vR; ~/ana's
#      .claude/settings.json and ~/loc's .claude/settings.local.json lose only the datastash line; old datastash cache
#      folders go to the datastash trash (the newest and the running one kept); the other plugin's cache is untouched.
#   3. A fresh real session loads vR and shows the person's line naming ~/ana's settings file; the running copy's old
#      folder goes too; doctor names no version problem.
#   4. Another fresh session: the line is not shown again.
#   5. A second throwaway HOME with only a project copy (no user copy): one session start in that project installs the
#      user copy at vR first, then removes the project copy.
#   6. (review H1) A third HOME: the user copy at vR is listed but turned off, a project copy is on: nothing is removed,
#      and doctor names why with `claude plugin enable ... --scope user` as the first fix.
# Exit 0 PASS, 1 FAIL, 2 can't run here (no tmux or claude). The throwaway folder goes to ~/trash at the end.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-one.XXXXXX")"
CAT="$WORK/catalog"; REL="$WORK/release.git"; RUN="dsone-$$"; FAILS=0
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

VR="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$REPO/plugins/datastash/.claude-plugin/plugin.json")"
VP=1.0.29; VU=1.0.60
G=(git -c user.name=e2e -c user.email=e2e@e2e.invalid -c commit.gpgsign=false -c tag.gpgsign=false)
SRC="$WORK/src"; mkdir -p "$SRC/plugins" "$CAT/.claude-plugin"
cp -r "$REPO/plugins/datastash" "$SRC/plugins/"; cp -r "$REPO/.claude-plugin" "$SRC/"
python3 -I - "$SRC/plugins/datastash/scripts/datastash" "$REL" <<'PY'
import sys
p, rel = sys.argv[1], sys.argv[2]
s = open(p).read()
old = 'RELEASE_REPO = "https://github.com/xlsx-for-ai-dev/datastash-claude-code.git"'
assert s.count(old) == 1
open(p, "w").write(s.replace(old, f'RELEASE_REPO = "{rel}"'))
PY
relabel() { sed -i "s/\"version\": \"[0-9.]*\"/\"version\": \"$1\"/" "$SRC/plugins/datastash/.claude-plugin/plugin.json"; }
(cd "$SRC" && "${G[@]}" init -q && relabel "$VP" && "${G[@]}" add -A && "${G[@]}" commit -qm "$VP" && "${G[@]}" tag "v$VP" \
  && relabel "$VU" && "${G[@]}" commit -qam "$VU" && "${G[@]}" tag "v$VU" \
  && relabel "$VR" && "${G[@]}" commit -qam "$VR" && "${G[@]}" tag "v$VR" && "${G[@]}" clone -q --bare . "$REL") \
  || { echo "CAN'T RUN: could not build the local release repo"; exit 2; }
say "local release repo: v$VP, v$VU and v$VR of this branch"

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
H=""; ENVV=()
home() {  # a fresh throwaway HOME for the person "sam"
  H="$WORK/$1/sam"; mkdir -p "$H"
  printf '{"hasCompletedOnboarding": true, "theme": "dark"}\n' > "$H/.claude.json"
  ENVV=(env -i "PATH=$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" "HOME=$H" USER=sam LOGNAME=sam
        TERM=xterm-256color LANG=C.UTF-8 DATASTASH_NO_NETWORK=1)
}
cc() { local d="$1"; shift; (cd "$d" && "${ENVV[@]}" "$CLAUDE_BIN" "$@" >/dev/null 2>&1); }
entries() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(" ".join(e["scope"]+"="+e["version"] for e in d["plugins"]["datastash@datastash"]))' "$H/.claude/plugins/installed_plugins.json" 2>/dev/null; }
caches() { ls "$H/.claude/plugins/cache/datastash/datastash" 2>/dev/null | sort -V | tr '\n' ' ' | sed 's/ $//'; }
PANE="$WORK/pane.txt"
session() {  # a real interactive session in folder $1; waits for its session start; prints the version it ran
  local dir="$1" f="$H/.config/datastash/state/version-seen.json" i
  mv "$f" "$WORK/seen-$RANDOM" 2>/dev/null
  tmux new-session -d -s "$RUN" -x 220 -y 50 -c "$dir" "$(printf '%q ' "${ENVV[@]}" "$CLAUDE_BIN")"
  for ((i = 0; i < 40; i++)); do
    tmux capture-pane -t "$RUN" -p | grep -q "trust this folder" && { tmux send-keys -t "$RUN" Down; sleep .5; tmux send-keys -t "$RUN" Enter; }
    [[ -s "$f" ]] && break; sleep 1
  done
  sleep 4
  tmux capture-pane -t "$RUN" -p -J > "$PANE"
  python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$f" 2>/dev/null || echo none
}
endsession() { tmux kill-session -t "$RUN" 2>/dev/null; sleep 1; }
ds() {  # the datastash command of copy $1, in folder ${DIR:-$H}
  local v="$1"; shift
  (cd "${DIR:-$H}" && "${ENVV[@]}" python3 "$H/.claude/plugins/cache/datastash/datastash/$v/scripts/datastash" "$@" 2>&1 | sed "s#$H#~#g")
}
selfupdate() {  # the person's own typed choice, as the plugin saves it
  (cd "$H" && "${ENVV[@]}" python3 -I - "$H/.claude/plugins/cache/datastash/datastash/$VU/scripts/datastash" "$1" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsx", sys.argv[1])
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsx", loader))
loader.exec_module(ds)
ds.set_self_update(sys.argv[2] == "on")
PY
  )
}
has_ds() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if "datastash@datastash" in d.get("enabledPlugins", {}) else 1)' "$1"; }

# ---- part A: the owner's Mac shape
home a
mkdir -p "$H/ana/.claude" "$H/loc"
printf '{"permissions": {"allow": ["Bash(ls)"]}, "enabledPlugins": {"other@x": true}}\n' > "$H/ana/.claude/settings.json"
pin "v$VP"; cc "$H" plugin marketplace add "$CAT"
cc "$H/ana" plugin install datastash@datastash --scope project
cc "$H/loc" plugin install datastash@datastash --scope local
pin "v$VU"; cc "$H" plugin marketplace update datastash; cc "$H" plugin install datastash@datastash --scope user
for v in 1.0.30 1.0.31 1.0.40 1.0.46 1.0.50 1.0.55; do mkdir -p "$H/.claude/plugins/cache/datastash/datastash/$v/scripts"; done
mkdir -p "$H/.claude/plugins/cache/othermkt/other/1.0.0"
pin "v$VR"  # the newest reviewed release, pinned in the catalog (self-update refreshes Claude Code's copy itself)
got="$(entries)"
[[ "$got" == "project=$VP local=$VP user=$VU" ]] && pass "A0: three copies installed ($got); caches: $(caches)" \
  || { fail "A0: installs ($got)"; exit 1; }

# 1
selfupdate off
v="$(session "$H")"; sleep 5; endsession
[[ "$v" == "$VU" && "$(entries)" == "project=$VP local=$VP user=$VU" ]] \
  && pass "A1: with self-update off, a session start (copy $v) changes nothing" || fail "A1: $v / $(entries)"
d="$(ds "$VU" doctor | grep -E '^([a-z]+: version|fix: )')"; echo "$d" | sed 's/^/    | /'
grep -q "^problem: version: datastash is installed in 3 scopes and project (~/ana) $VP, local (~/loc) $VP should be removed" <<<"$d" \
  && grep -q 'turn on self-update' <<<"$d" \
  && grep -qx "fix: cd ~/ana && claude plugin uninstall datastash@datastash --scope project --keep-data" <<<"$d" \
  && grep -qx "fix: cd ~/loc && claude plugin uninstall datastash@datastash --scope local --keep-data" <<<"$d" \
  && pass "A1: doctor names each extra copy, why, and the exact fix lines" || fail "A1: doctor's lines"

# 2
selfupdate on
v="$(session "$H")"
for ((i = 0; i < 120; i++)); do [[ "$(entries)" == "user=$VR" ]] && break; sleep 1; done
sleep 3; endsession
got="$(entries)"
rec="$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("result"), [(r["scope"], r["result"]) for r in d.get("scopes") or []])' "$H/.config/datastash/state/self-update.json" 2>/dev/null | sed "s#$H#~#g")"
say "self-update record: $rec"
[[ "$v" == "$VU" && "$got" == "user=$VR" ]] && pass "A2: one session start (copy $v) left exactly one copy: $got" \
  || fail "A2: after the session start: $v / $got"
! has_ds "$H/ana/.claude/settings.json" \
  && python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d["permissions"]["allow"] == ["Bash(ls)"] and d["enabledPlugins"] == {"other@x": True} else 1)' "$H/ana/.claude/settings.json" \
  && pass "A2: ~/ana/.claude/settings.json lost only the datastash line" || fail "A2: ~/ana settings: $(cat "$H/ana/.claude/settings.json")"
! has_ds "$H/loc/.claude/settings.local.json" && pass "A2: ~/loc/.claude/settings.local.json lost the datastash line" \
  || fail "A2: ~/loc settings"
c="$(caches)"
[[ "$c" == "$VU $VR" ]] && pass "A2: datastash cache keeps the running copy and the newest ($c)" || fail "A2: cache folders: $c"
t="$(ls "$H/.config/datastash/trash/plugin-versions" 2>/dev/null | sed 's/-.*//' | sort -V | tr '\n' ' ')"
say "datastash trash: $t"
[[ "$t" == "$VP 1.0.30 1.0.31 1.0.40 1.0.46 1.0.50 1.0.55 " ]] && pass "A2: the old cache folders were moved to the datastash trash" \
  || fail "A2: trash: $t"
[[ -d "$H/.claude/plugins/cache/othermkt/other/1.0.0" ]] && pass "A2: the other plugin's cache is untouched" || fail "A2: other plugin's cache"

# 3
v="$(session "$H")"; sleep 3; endsession
sed 's/^/    | /' "$PANE" | grep -i "datastash" | head -5
line="Removed another datastash copy in ~/ana; this changed ~/ana/.claude/settings.json."
[[ "$v" == "$VR" ]] && pass "A3: a fresh session loads $v" || fail "A3: the fresh session loaded $v"
grep -qF "$line" "$PANE" && pass "A3: the person saw: $line" || fail "A3: the project line was not shown"
for ((i = 0; i < 20; i++)); do [[ "$(caches)" == "$VR" ]] && break; sleep 1; done
[[ "$(caches)" == "$VR" ]] && pass "A3: the old running copy's folder went too; cache: $(caches)" || fail "A3: cache: $(caches)"
d="$(ds "$VR" doctor | grep -E '^[a-z]+: version')"; echo "$d" | sed 's/^/    | /'
grep -q "^problem: version" <<<"$d" && fail "A3: doctor still names a version problem" || pass "A3: doctor names no version problem"
grep -q "installed: user $VR;" <<<"$d" && pass "A3: doctor: installed: user $VR" || fail "A3: doctor's installed list"

# 4
v="$(session "$H")"; endsession
grep -qF "Removed another datastash copy" "$PANE" && fail "A4: the line was shown again" || pass "A4: the line is shown once only"

# ---- part B: no user copy, only a project copy
home b
mkdir -p "$H/ana"
pin "v$VP"; cc "$H" plugin marketplace add "$CAT"; cc "$H/ana" plugin install datastash@datastash --scope project
pin "v$VR"
[[ "$(entries)" == "project=$VP" ]] && pass "B0: only a project copy ($(entries))" || { fail "B0: $(entries)"; exit 1; }
v="$(session "$H/ana")"
for ((i = 0; i < 120; i++)); do [[ "$(entries)" == "user=$VR" ]] && break; sleep 1; done
endsession
[[ "$v" == "$VP" && "$(entries)" == "user=$VR" ]] \
  && pass "B1: one session start in ~/ana (copy $v) installed the user copy at $VR, then removed the project copy" \
  || fail "B1: $v / $(entries)"
v="$(session "$H/ana")"; endsession
[[ "$v" == "$VR" ]] && pass "B2: a fresh session in ~/ana loads the user copy $v" || fail "B2: loaded $v"
grep -qF "Removed another datastash copy in ~/ana; this changed ~/ana/.claude/settings.json." "$PANE" \
  && pass "B2: the person saw the ~/ana line" || fail "B2: no ~/ana line"

# ---- part C (review H1): the user copy is listed but turned off; the project copy is the one that loads
home c
mkdir -p "$H/ana"
pin "v$VP"; cc "$H" plugin marketplace add "$CAT"; cc "$H/ana" plugin install datastash@datastash --scope project
pin "v$VR"; cc "$H" plugin marketplace update datastash; cc "$H" plugin install datastash@datastash --scope user
cc "$H" plugin disable datastash@datastash --scope user
[[ "$(entries)" == "project=$VP user=$VR" ]] && pass "C0: project copy on, user copy $VR off ($(entries))" \
  || { fail "C0: $(entries)"; exit 1; }
v="$(session "$H/ana")"
for ((i = 0; i < 60; i++)); do
  r="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("result"))' "$H/.config/datastash/state/self-update.json" 2>/dev/null)"
  [[ -n "$r" && "$r" != "checking" ]] && break; sleep 1
done
endsession
say "session copy $v, self-update result: $r"
[[ "$(entries)" == "project=$VP user=$VR" ]] && has_ds "$H/ana/.claude/settings.json" \
  && pass "C1: with the user copy off, the project copy stays (the one copy that loads)" || fail "C1: $(entries)"
grep -qF "Removed another datastash copy" "$PANE" && fail "C1: a removal line was shown" || pass "C1: no removal line"
d="$(DIR="$H/ana" ds "$VP" doctor | grep -E '^(problem: version|fix: )')"; echo "$d" | sed 's/^/    | /'
grep -q "the user copy is turned off in ~/.claude/settings.json" <<<"$d" \
  && [[ "$(grep '^fix: ' <<<"$d" | head -1)" == "fix: claude plugin enable datastash@datastash --scope user" ]] \
  && pass "C1: doctor says the user copy is off, with the enable fix first" || fail "C1: doctor's lines"

if ((FAILS)); then say "FAIL ($FAILS)"; exit 1; fi
say "PASS"
