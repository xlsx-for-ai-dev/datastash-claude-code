#!/usr/bin/env bash
# Run the plugin's unit tests by set (XLI-542).
#   test/run-sets.sh install [FILE...]   the install set (test/install-set.txt), plus any extra test files given
#   test/run-sets.sh function [FILE...]  every other test/test_*.py file, plus any extra test files given
#   test/run-sets.sh all                 both sets, one after the other (the release check)
#   test/run-sets.sh check               proves each test is in exactly one set: the two sets' counts add up to the
#                                        whole suite's, and every name in the install list is a real test file
# While building, a card runs its own set plus the test files it changed, e.g.
#   test/run-sets.sh function test/test_xli530.py
# Each test file runs in its own pytest process (JOBS at a time, default 8), so no file sees another file's leftovers in
# the shared throwaway HOME, and a run that ends before its summary line counts as a failure.
set -euo pipefail
cd "$(dirname "$0")/.."

install_files() {
  local f
  while IFS= read -r f; do
    f="${f%%#*}"; f="${f//[[:space:]]/}"
    [ -n "$f" ] || continue
    [ -f "test/$f" ] || { echo "run-sets: test/install-set.txt names test/$f, which does not exist" >&2; exit 2; }
    printf 'test/%s\n' "$f"
  done < test/install-set.txt
}

function_files() {
  local inst f
  inst="$(install_files)"
  for f in test/test_*.py; do
    grep -qxF "$f" <<<"$inst" || printf '%s\n' "$f"
  done
}

collected() {  # number of tests pytest collects from the given files
  python3 -m pytest -q --collect-only "$@" 2>/dev/null | grep -c '::' || true
}

set_name="${1:-}"; shift || true
case "$set_name" in
  install)  mapfile -t files < <(install_files) ;;
  function) mapfile -t files < <(function_files) ;;
  all)
    "$0" install && "$0" function
    exit $? ;;
  check)
    mapfile -t ins < <(install_files)
    mapfile -t fun < <(function_files)
    all_files=(test/test_*.py)
    ni=$(collected "${ins[@]}"); nf=$(collected "${fun[@]}"); na=$(collected test)
    echo "install: ${#ins[@]} files, $ni tests"
    echo "function: ${#fun[@]} files, $nf tests"
    echo "all: ${#all_files[@]} files, $na tests"
    if [ $(( ${#ins[@]} + ${#fun[@]} )) -ne "${#all_files[@]}" ] || [ $(( ni + nf )) -ne "$na" ]; then
      echo "run-sets: the two sets do not add up to the whole suite" >&2; exit 1
    fi
    dup=$(printf '%s\n' "${ins[@]}" | sort | uniq -d)
    [ -z "$dup" ] || { echo "run-sets: listed twice in test/install-set.txt: $dup" >&2; exit 1; }
    echo "ok: every test is in exactly one set"
    exit 0 ;;
  *) echo "usage: test/run-sets.sh install|function|all|check [TEST_FILE...]" >&2; exit 2 ;;
esac
# Some tests read the real process table above them (the person gate's "nested Claude Code" and "headless" checks), and
# npm's node or a headless Claude Code above the run makes them fail. So the set runs detached (setsid, its parent
# gone), the same under npm, a terminal or an agent, and this process only shows its output and its result.
if [ -z "${RUN_SETS_DETACHED:-}" ]; then
  out="$(mktemp -d)"
  OUT="$out" RUN_SETS_DETACHED=1 setsid -f sh -c '"$0" "$@" > "$OUT/log" 2>&1; echo $? > "$OUT/rc"' \
    "$0" "$set_name" "$@" < /dev/null
  until [ -s "$out/rc" ]; do sleep 1; done
  cat "$out/log"
  exit "$(cat "$out/rc")"
fi
for f in "$@"; do
  [ -f "$f" ] || { echo "run-sets: no such test file: $f" >&2; exit 2; }
  printf '%s\n' "${files[@]}" | grep -qxF "$f" || files+=("$f")
done

logs="$(mktemp -d)"
start=$(date +%s)
echo "== $set_name set: ${#files[@]} files, ${JOBS:-8} at a time"
printf '%s\n' "${files[@]}" | xargs -P "${JOBS:-8}" -I{} sh -c \
  'python3 -m pytest -q -p no:cacheprovider "$1" > "$2/$(basename "$1").log" 2>&1; echo $? > "$2/$(basename "$1").rc"' \
  _ {} "$logs"
bad=0; passed=0; skipped=0
: > "$logs/failed"
for f in "${files[@]}"; do
  b="$(basename "$f")"; rc="$(cat "$logs/$b.rc" 2>/dev/null || echo none)"
  sum="$( (grep -E '(passed|failed|error|skipped|no tests ran).* in [0-9.]+s' "$logs/$b.log" || true) | tail -1 | tr -d '=' | sed 's/^ *//')"
  p=$(grep -oE '[0-9]+ passed' <<<"$sum" | grep -oE '^[0-9]+' || echo 0)
  s=$(grep -oE '[0-9]+ skipped' <<<"$sum" | grep -oE '^[0-9]+' || echo 0)
  passed=$((passed + p)); skipped=$((skipped + s))
  if [ "$rc" != 0 ] || [ -z "$sum" ]; then
    bad=1; echo "$f" >> "$logs/failed"; echo "FAIL $f (exit $rc): ${sum:-the run ended before its summary line}"
    tail -n 40 "$logs/$b.log" | sed 's/^/    /'
  fi
done
want=$(collected "${files[@]}")
echo "== $set_name set: ${#files[@]} files, $passed passed, $skipped skipped of $want collected, $(( $(date +%s) - start ))s"
if [ "$bad" = 0 ] && [ $((passed + skipped)) -ne "$want" ]; then
  echo "run-sets: $((want - passed - skipped)) collected tests did not run" >&2; bad=1
fi
# XLI-757: the test picker in shadow beside every full set run (no extra files). It never skips a test, and nothing it
# does changes this run's exit code or summary: its own output shows only when it exits 0, else one "cannot check" line.
# XLI-845: it gets SELECT_TIMEOUT seconds (a positive number up to 300; unset = 60; else 60 and one note line)
# through the python3 wrapper below (no coreutils `timeout`: macOS has none); past that the wrapper kills the picker's
# process group by the picker's own PID and exits 124.
if [ $# -eq 0 ]; then
  if [ -f tools/split/select.py ] && ! command -v python3 > /dev/null; then
    echo "shadow: cannot check (no python3)"
  elif [ -f tools/split/select.py ]; then
    printf '%s\n' "${files[@]}" > "$logs/files"; src=0; limit=${SELECT_TIMEOUT-60}
    case $limit in *[!0-9.]* | *.*.*) limit= ;; esac
    whole=${limit%%.*}; whole=${whole#"${whole%%[!0]*}"}; frac=${limit#"${limit%%.*}"}
    case ${#whole}:$whole:$frac in 3:300:*[1-9]*) limit= ;; [0-2]:* | 3:[12]??:* | 3:300:*) ;; *) limit= ;; esac
    case $limit in *[1-9]*) ;; *) limit=60
      echo "shadow: SELECT_TIMEOUT is not a positive number of seconds up to 300; using 60" ;; esac
    bound='import os, signal, subprocess, sys
t = float(sys.argv[1])
p = subprocess.Popen(sys.argv[2:], start_new_session=True)
try:
    rc = p.wait(t)
except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL); p.wait(); rc = 124
sys.exit(rc if rc >= 0 else 128 - rc)'
    python3 -I -c "$bound" "$limit" python3 -I tools/split/select.py record --repo . --set "$set_name" \
      --files "$logs/files" --failed "$logs/failed" --rc "$bad" > "$logs/select.out" 2> "$logs/select.err" || src=$?
    if [ "$src" = 0 ]; then cat "$logs/select.out"
    elif [ "$src" = 124 ]; then echo "shadow: cannot check (timeout)"
    else echo "shadow: cannot check (select.py exit $src: $(tail -n 1 "$logs/select.err"))"; fi
  else
    echo "shadow: cannot check (tools/split/select.py not found)"
  fi
fi
[ "$bad" = 0 ] && echo "ok: $set_name set passed" || { echo "FAILED: $set_name set (each file's log: $logs)" >&2; exit 1; }
