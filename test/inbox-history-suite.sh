#!/usr/bin/env bash
# test/inbox-history-suite.sh — XLI-891: the inbox history regression suite (plugin half). Every inbox card's trial
# runs it, and a card is not done unless it is green.
#   test/inbox-history-suite.sh          run every file test/inbox_history_rows.tsv names plus test/test_inbox_history.py
#                                        (whole files), one pytest process per file; junit per file to $OUT/<file>.xml
#                                        (OUT: a folder; default a new one under TMPDIR). Exit 0 only if every file passed.
#   test/inbox-history-suite.sh --list   print those files, one per line, and run nothing
# Exit 2: a usage error, or the rows list missing or naming a file that does not exist.
# Like test/run-sets.sh, the run is detached (setsid, its parent gone): some tests read the process table above them.
set -euo pipefail
cd "$(dirname "$0")/.."

ROWS=test/inbox_history_rows.tsv
SUITE=test/test_inbox_history.py

[ -f "$ROWS" ] || { echo "inbox-history-suite: $ROWS is missing" >&2; exit 2; }
mapfile -t files < <({ tail -n +2 "$ROWS" | cut -f3 | grep -v '^$' || true; echo "$SUITE"; } | sort -u)
for f in "${files[@]}"; do
  [ -f "$f" ] || { echo "inbox-history-suite: $ROWS names $f, which does not exist" >&2; exit 2; }
done

case "${1:-}" in
  --list) [ $# -eq 1 ] || { echo "usage: $0 [--list]" >&2; exit 2; }
          printf '%s\n' "${files[@]}"; exit 0 ;;
  "") ;;
  *) echo "usage: $0 [--list]" >&2; exit 2 ;;
esac

out="${OUT:-$(mktemp -d)}"
mkdir -p "$out"
if [ -z "${INBOX_HISTORY_DETACHED:-}" ]; then
  : > "$out/suite.log"; : > "$out/suite.rc"  # empty until the detached run writes its exit code
  OUT="$out" INBOX_HISTORY_DETACHED=1 setsid -f sh -c '"$0" > "$OUT/suite.log" 2>&1; echo $? > "$OUT/suite.rc"' "$0" < /dev/null
  until [ -s "$out/suite.rc" ]; do sleep 1; done
  cat "$out/suite.log"
  exit "$(cat "$out/suite.rc")"
fi

echo "== inbox history suite: ${#files[@]} files; junit: $out/<file>.xml"
bad=0
for f in "${files[@]}"; do
  b="$(basename "$f" .py)"
  rc=0
  python3 -m pytest -q -p no:cacheprovider "$f" --junitxml="$out/$b.xml" > "$out/$b.log" 2>&1 || rc=$?
  sum="$( (grep -E '(passed|failed|error|skipped|no tests ran).* in [0-9.]+s' "$out/$b.log" || true) | tail -1 | tr -d '=' | sed 's/^ *//')"
  if [ "$rc" != 0 ] || [ -z "$sum" ]; then
    bad=1; echo "FAIL $f (exit $rc): ${sum:-the run ended before its summary line}"
    tail -n 40 "$out/$b.log" | sed 's/^/    /'
  else
    echo "ok   $f: $sum"
  fi
done
[ "$bad" = 0 ] && echo "ok: inbox history suite passed" || { echo "FAILED: inbox history suite (each file's log: $out)" >&2; exit 1; }
