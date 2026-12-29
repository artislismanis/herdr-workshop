#!/usr/bin/env bats
# .github/ci-part.sh, which splits the suites for ci.yml, and the job that needs every part.

load helpers

setup() {
  CI="$REPO_ROOT/.github/workflows/ci.yml"
  REPO="$BATS_TEST_TMPDIR/repo"
  mkdir -p "$REPO/.github" "$REPO/tests" "$REPO/plugins/workshop/tests/deep"
  cp "$REPO_ROOT/.github/ci-part.sh" "$REPO_ROOT/.github/ci-times.py" "$REPO/.github/"
  : >"$REPO/.github/ci-times.txt"
  for file in tests/{a,b,c}.bats plugins/workshop/tests/{test_a.py,test_b.py,fakes.py,deep/c_test.py}; do echo x >"$REPO/$file"; done
  git -C "$REPO" init -q
  git -C "$REPO" add .
}

# log <number> "<file> <seconds>"...: save one CI log.
log() {
  local run="$1"
  shift
  printf 'bats (1)\tbats\t2026-01-01T00:00:00.0000000Z ci-time %s\n' "$@" >"$BATS_TEST_TMPDIR/run$run.log"
}

# The files of each bats part, one line a part.
parts() {
  local i
  for ((i = 0; i < $1; i++)); do "$REPO/.github/ci-part.sh" bats "$i" "$1" | paste -sd' '; done
}

@test "the parts follow the measured times, not the sizes" {
  head -c 90000 /dev/zero >"$REPO/tests/c.bats"
  printf 'tests/%s\n' 'a.bats 90' 'b.bats 50' 'c.bats 30' >"$REPO/.github/ci-times.txt"
  [ "$(parts 2)" = "$(printf '%s\n' tests/a.bats 'tests/b.bats tests/c.bats')" ]
}

@test "a new file with no time weighs by its size and is in one part" {
  printf 'tests/%s\n' 'a.bats 10' 'b.bats 10' 'c.bats 10' >"$REPO/.github/ci-times.txt"
  echo 'a much longer test file than each of the others' >"$REPO/tests/new.bats"
  git -C "$REPO" add .
  [ "$(parts 2 | head -1)" = tests/new.bats ]
  [ "$(parts 2 | tr ' ' '\n' | grep -c new.bats)" -eq 1 ]
  "$REPO/.github/ci-part.sh" bats check 2
}

@test "by a saved set of times and files, the heaviest part of each suite is within 10% of the lightest" {
  local path bytes seconds suite count i
  rm "$REPO"/tests/*.bats "$REPO"/plugins/workshop/tests/{test_*.py,deep/c_test.py}
  while read -r path bytes seconds; do
    head -c "$bytes" /dev/zero >"$REPO/$path"
    echo "$path $seconds" >>"$REPO/.github/ci-times.txt"
  done <"$REPO_ROOT/tests/ci-parts-saved.txt"

  for suite in bats:2 workshop:6; do
    count="${suite#*:}" suite="${suite%:*}"
    for ((i = 0; i < count; i++)); do
      "$REPO/.github/ci-part.sh" "$suite" "$i" "$count" |
        awk 'NR == FNR { took[$1] = $2; next } { sum += took[$1] } END { print sum }' "$REPO/.github/ci-times.txt" -
    done | sort -g >"$BATS_TEST_TMPDIR/loads"
    cat "$BATS_TEST_TMPDIR/loads"
    awk 'NR == 1 { low = $1 } END { exit !(low > 0 && $1 <= low * 1.1) }' "$BATS_TEST_TMPDIR/loads"
  done
}

@test "the times file has the median of five runs, and four are refused" {
  local run
  for run in 1 2 3 4 5; do log "$run" "tests/a.bats $((run * run)).000" "tests/b.bats $run.500"; done
  run "$REPO/.github/ci-times.py" "$BATS_TEST_TMPDIR"/run[1-4].log
  [ "$status" -eq 1 ]
  [[ "$output" == *"4 logs, and it takes 5 green runs"* ]]
  [ ! -s "$REPO/.github/ci-times.txt" ]

  "$REPO/.github/ci-times.py" "$BATS_TEST_TMPDIR"/run*.log
  [ "$(cat "$REPO/.github/ci-times.txt")" = "$(printf 'tests/%s\n' 'a.bats 9.000' 'b.bats 3.500')" ]

  echo 'no times here' >"$BATS_TEST_TMPDIR/run5.log"
  run "$REPO/.github/ci-times.py" "$BATS_TEST_TMPDIR"/run*.log
  [ "$status" -eq 1 ]
  [[ "$output" == *"run5.log"* ]]
}

@test "the report of a bats run and of a pytest run gives the seconds of each file" {
  cat >"$BATS_TEST_TMPDIR/bats.xml" <<'END'
<testsuites><testsuite name="a.bats"><testcase classname="a.bats" name="one" time="1.5"/><testcase classname="a.bats" name="two" time="0.25"/></testsuite></testsuites>
END
  cat >"$BATS_TEST_TMPDIR/pytest.xml" <<'END'
<testsuites><testsuite name="pytest"><testcase classname="plugins.workshop.tests.test_a.Some" name="one" time="2"/><testcase classname="plugins.workshop.tests.deep.c_test" name="two" time="3"/><testcase classname="" name="plugins.workshop.tests.test_b" time="0"/></testsuite></testsuites>
END
  cd "$REPO"
  [ "$(.github/ci-times.py report "$BATS_TEST_TMPDIR/bats.xml" tests)" = "ci-time tests/a.bats 1.750" ]
  [ "$(.github/ci-times.py report "$BATS_TEST_TMPDIR/pytest.xml" .)" = "$(printf 'ci-time plugins/workshop/tests/%s\n' 'deep/c_test.py 3.000' 'test_a.py 2.000' 'test_b.py 0.000')" ]
}

@test "ci.yml reports the times of each suite" {
  [ "$(grep -c 'ci-times.py report "\$RUNNER_TEMP/report.xml"' "$CI")" -eq 2 ]
  grep -q -- '--report-formatter junit --output "\$RUNNER_TEMP"' "$CI"
  grep -q -- '--junit-xml="\$RUNNER_TEMP/report.xml"' "$CI"
}

@test "property: any tree and times split each file once, the same each time, by the seconds written" {
  local seed i n run parts want
  for seed in {1..25}; do
    RANDOM=$seed
    rm "$REPO"/tests/*.bats
    n=$((RANDOM % 12 + 4))
    parts=$((RANDOM % 3 + 2))
    local times=("tests/gone.bats 7.000")
    for ((i = 0; i < n; i++)); do
      head -c $((RANDOM % 3000 + 1)) /dev/zero >"$REPO/tests/f$i.bats"
      times+=("tests/f$i.bats $((RANDOM % 90 + 1)).$((RANDOM % 900 + 100))")
    done
    for run in 1 2 3 4 5; do log "$run" "${times[@]}"; done
    "$REPO/.github/ci-times.py" "$BATS_TEST_TMPDIR"/run*.log
    git -C "$REPO" add -A

    "$REPO/.github/ci-part.sh" bats check "$parts"
    want="$(printf '%s\n' "${times[@]:1}" | LC_ALL=C sort -k2,2gr -k1,1 | awk -v parts="$parts" '
      { to = 0; for (i = 1; i < parts; i++) if (load[i] + 0 < load[to] + 0) to = i; load[to] += $2; held[to] = held[to] (held[to] ? " " : "") $1 }
      END { for (i = 0; i < parts; i++) print held[i] }')"
    [ "$(parts "$parts")" = "$want" ]
    [ "$(parts "$parts")" = "$want" ]

    # Some with no time, and the parts still hold each file once.
    sed -i '1~2d' "$REPO/.github/ci-times.txt"
    "$REPO/.github/ci-part.sh" bats check "$parts"
    [ "$(parts "$parts")" = "$(parts "$parts")" ]
  done
}

@test "every ci.yml job has a time limit, a new one too" {
  # Each job of a workflow with its timeout-minutes, or none.
  limits() {
    awk '/^jobs:$/ { on = 1; next } on && /^  [^ #]/ { job[++n] = $1 } on && /^    timeout-minutes: / { limit[n] = $2 }
      END { for (i = 1; i <= n; i++) print job[i], (i in limit ? limit[i] : "none") }' "$1"
  }
  [ "$(limits "$CI" | paste -sd' ')" = "checks: 6 bats: 6 workshop: 25 test: 1" ]
  { cat "$CI"; printf '  new_job2:\n    runs-on: ubuntu-24.04\n'; } >"$BATS_TEST_TMPDIR/ci.yml"
  [[ "$(limits "$BATS_TEST_TMPDIR/ci.yml")" == *"new_job2: none"* ]]
}

@test "ci.yml splits workshop into six parts and bats into two" {
  matrix() { sed -n "/^  $1:\$/,/^    env:/s/^        part: \\[\\(.*\\)\\]\$/\\1/p" "$CI"; }
  [ "$(matrix workshop)" = "1, 2, 3, 4, 5, 6" ]
  [ "$(matrix bats)" = "1, 2" ]
}

@test "property: six workshop parts hold each tracked test file in one part and no other" {
  local seed i n dir name part tests="$REPO/plugins/workshop/tests"
  local dirs=('' deep/ deep/er/)
  for seed in {1..25}; do
    RANDOM=$seed
    rm -r "$tests"
    mkdir -p "$tests/deep/er"
    : >"$REPO/.github/ci-times.txt"
    : >"$BATS_TEST_TMPDIR/want"
    n=$((RANDOM % 20 + 6))
    for ((i = 0; i < n; i++)); do
      dir="${dirs[RANDOM % 3]}" name="test_$i.py"
      if ((RANDOM % 2)); then name="f${i}_test.py"; fi
      head -c $((RANDOM % 3000 + 1)) /dev/zero >"$tests/$dir$name"
      echo "plugins/workshop/tests/$dir$name" >>"$BATS_TEST_TMPDIR/want"
      if ((RANDOM % 4)); then echo "plugins/workshop/tests/$dir$name $((RANDOM % 300 + 1))" >>"$REPO/.github/ci-times.txt"; fi
    done
    echo x >"$tests/fakes.py"
    git -C "$REPO" add -A

    for part in {0..5}; do "$REPO/.github/ci-part.sh" workshop "$part" 6; done >"$BATS_TEST_TMPDIR/held"
    diff <(sort "$BATS_TEST_TMPDIR/want") <(sort "$BATS_TEST_TMPDIR/held")
    "$REPO/.github/ci-part.sh" workshop check 6
  done
}

@test "the parts hold each test file once, in folders below too, and no helper" {
  for part in 0 1; do "$REPO/.github/ci-part.sh" workshop "$part" 2; done >"$BATS_TEST_TMPDIR/held"
  run sort "$BATS_TEST_TMPDIR/held"
  [ "$output" = "$(printf 'plugins/workshop/tests/%s\n' deep/c_test.py test_a.py test_b.py)" ]
  run "$REPO/.github/ci-part.sh" workshop check 2
  [ "$status" -eq 0 ]
}

@test "the check fails and names a tracked file that no part holds" {
  rm "$REPO/tests/b.bats"
  run "$REPO/.github/ci-part.sh" bats check 2
  [ "$status" -eq 1 ]
  [[ "$output" == *"< tests/b.bats"* ]]
}

@test "an empty part fails, as pytest without a file would run them all" {
  run "$REPO/.github/ci-part.sh" bats 3 4
  [ "$status" -ne 0 ]
  [[ "$output" == *"part 3 of 4 is empty"* ]]
}

@test "the test job needs every other job and passes only when each one succeeded" {
  jobs="$(sed -n '/^jobs:/,$s/^  \([a-z-]*\):$/\1/p' "$CI" | grep -vx test | paste -sd, | sed 's/,/, /g')"
  [ -n "$jobs" ]
  test_job="$(sed -n '/^  test:$/,$p' "$CI")"
  [[ "$test_job" == *"    needs: [$jobs]"* ]]
  [[ "$test_job" == *"    if: always()"* ]]

  guard="$(sed -n '/^        run: |$/,$s/^          //p' <<<"$test_job")"
  [ -n "$guard" ]
  RESULTS="success success success" run bash -e -c "$guard"
  [ "$status" -eq 0 ]
  for bad in "success failure success" "success success skipped" "cancelled success success" "success success" ""; do
    RESULTS="$bad" run bash -e -c "$guard"
    [ "$status" -ne 0 ]
  done
}

@test "property: the test job passes only if every needed job passed" {
  local guard one two three results=(success failure cancelled skipped)
  guard="$(sed -n '/^  test:$/,$p' "$CI" | sed -n '/^        run: |$/,$s/^          //p')"
  [ -n "$guard" ]
  for one in "${results[@]}"; do
    for two in "${results[@]}"; do
      for three in "${results[@]}"; do
        RESULTS="$one $two $three" run bash -e -c "$guard"
        if [ "$one $two $three" = "success success success" ]; then
          [ "$status" -eq 0 ]
        else
          [ "$status" -ne 0 ]
        fi
      done
    done
  done
}
