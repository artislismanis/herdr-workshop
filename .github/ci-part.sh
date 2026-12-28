#!/usr/bin/env bash
# ci-part.sh <bats|workshop> <part> <parts>: print the test files of one part, counted from 0.
# ci-part.sh <bats|workshop> check <parts>: fail unless the parts hold each tracked test file once.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

suite="$1" part="$2" parts="$3"
case "$suite" in
  bats) dir=tests names=('*.bats') ;;
  workshop) dir=plugins/workshop/tests names=('test_*.py' '*_test.py') ;;
  *) echo "ci-part: no suite $suite" >&2; exit 1 ;;
esac

# The heaviest file goes first, each to the lightest part.
split() {
  local name
  for name in "${names[@]}"; do find "$dir" -type f -name "$name" -printf '%s %p\n'; done |
    LC_ALL=C sort -u -k2 |
    awk '
      FILENAME != "-" { took[$1] = $2; next }
      { size[++n] = $1; path[n] = $2; if ($2 in took) { secs += took[$2]; bytes += $1 } }
      END {
        rate = secs ? secs / bytes : 0.001
        for (i = 1; i <= n; i++) printf "%.3f %s\n", (path[i] in took ? took[path[i]] : size[i] * rate), path[i]
      }' .github/ci-times.txt - |
    LC_ALL=C sort -k1,1gr -k2,2 |
    awk -v part="$1" -v parts="$parts" '
      {
        to = 0
        for (i = 1; i < parts; i++) if (load[i] + 0 < load[to] + 0) to = i
        load[to] += $1
        if (to == part) { print $2; found = 1 }
      }
      END { if (!found) { print "ci-part: part " part " of " parts " is empty" > "/dev/stderr"; exit 1 } }'
}

if [ "$part" != check ]; then
  split "$part"
  exit
fi

held="$(for ((i = 0; i < parts; i++)); do split "$i"; done | LC_ALL=C sort)"
tracked="$(for name in "${names[@]}"; do git ls-files ":(glob)$dir/**/$name"; done | LC_ALL=C sort -u)"
[ -n "$tracked" ] || { echo "ci-part: git has no $suite test files" >&2; exit 1; }
if ! diff <(echo "$tracked") <(echo "$held"); then
  echo "ci-part: the $parts $suite parts don't hold each tracked test file once" >&2
  exit 1
fi
echo "$parts $suite parts hold each of $(wc -l <<<"$tracked") test files once"
