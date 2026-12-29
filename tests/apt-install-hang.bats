#!/usr/bin/env bats
# .github/apt-install.sh where apt-get hangs, against a fake apt-get.

load helpers

setup() {
  local bin="$BATS_TEST_TMPDIR/bin"
  export CALLS="$BATS_TEST_TMPDIR/calls" PLAN="$BATS_TEST_TMPDIR/plan" SLEEPS="$BATS_TEST_TMPDIR/sleeps"
  export APT_UBUNTU_SOURCES="$BATS_TEST_TMPDIR/sources" APT_TIMEOUT=0.5 PATH="$bin:$PATH"
  mkdir -p "$bin" && touch "$APT_UBUNTU_SOURCES"
  # The sleep holds none of bats' pipes, or `run` would wait for one left behind.
  cat >"$bin/apt-get" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >>"$CALLS"
read -ra steps 2>/dev/null <"$PLAN.$1"
step="${steps[$(grep -c "^$1 " "$CALLS") - 1]:-0}"
[ "$step" != stubborn ] || trap '' TERM
case "$step" in
  hang | stubborn) sleep 10 >/dev/null 2>&1 3>&- & echo $! >>"$SLEEPS"; wait ;;
  *) exit "$step" ;;
esac
FAKE
  printf '#!/bin/sh\necho "$*" >>"$CALLS.sudo"\nexec "$@"\n' >"$bin/sudo"
  chmod +x "$bin/apt-get" "$bin/sudo"
  # CI has GNU's timeout. The uutils one leaves the children of a call it killed.
  if command -v gnutimeout >/dev/null; then ln -s "$(command -v gnutimeout)" "$bin/timeout"; fi
}

# plan <update or install> <step>...: the n-th such call does the n-th step, and exits 0 with none.
# A step is an exit code, `hang`, or `stubborn`, which hangs and ignores TERM.
plan() { echo "${*:2}" >"$PLAN.$1"; }
apt_install() { run "$REPO_ROOT/.github/apt-install.sh" socat; }
calls() { cut -d' ' -f1 "$CALLS" | paste -sd' '; }

no_sleep_left() {
  sleep 0.3 # a killed one takes a moment to go
  [ -s "$SLEEPS" ]
  ! ps -o stat= -p "$(paste -sd, "$SLEEPS")" | grep -v '^Z'
}

@test "a call that hangs once gets one more try, with the same options" {
  plan update hang
  plan install hang
  apt_install
  [ "$status $(calls)" = "0 update update install install" ]
  [ "$(uniq "$CALLS")" = "$(printf '%s\n' "update -o Dir::Etc::sourcelist=$APT_UBUNTU_SOURCES -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0" 'install -y socat')" ]
  no_sleep_left
}

@test "a second hang fails and says so last, and after update no install starts" {
  local command want
  for command in update:'update update' install:'update install install'; do
    want="${command#*:}" command="${command%:*}"
    rm -f "$CALLS" "$PLAN".*
    plan "$command" hang hang
    apt_install
    [ "$status $(calls)" = "124 $want" ]
    [ "${lines[-1]}" = "apt-install: apt-get $command hung twice" ]
  done
  no_sleep_left
}

@test "a plain error keeps its code, at once or on the second try, with no third" {
  plan update 100
  apt_install
  [ "$status $(calls)" = "100 update" ]
  rm "$CALLS"
  plan update hang 100
  apt_install
  [ "$status $(calls)" = "100 update update" ]
}

@test "a call that ignores TERM is killed, counts as a hang and leaves no child" {
  plan update stubborn stubborn
  apt_install
  [ "$status $(calls)" = "137 update update" ] # 137: timeout had to kill it
  no_sleep_left
}

@test "timeout runs under sudo, with 120 seconds where the limit is empty or unset" {
  APT_TIMEOUT='' apt_install
  unset APT_TIMEOUT
  apt_install
  [ "$(grep -c '^timeout -k 5 120 apt-get ' "$CALLS.sudo")" -eq 4 ]
}

@test "property: each call runs a second time only after a hang, and never a third" {
  local seed command step steps want code said pool=(0 hang error)
  for seed in {1..25}; do
    RANDOM=$seed
    rm -f "$CALLS" "$PLAN".*
    want=() code=0 said=""
    for command in update install; do
      steps=()
      for _ in 1 2 3; do # the script must never reach the third
        step="${pool[RANDOM % 3]}"
        steps+=("${step/error/$((RANDOM % 123 + 1))}") # short of the codes of timeout
      done
      plan "$command" "${steps[@]}"
      [ "$code" = 0 ] || continue
      want+=("$command") code="${steps[0]}"
      [ "$code" != hang ] || { want+=("$command") code="${steps[1]}"; }
      [ "$code" != hang ] || code=124 said="apt-get $command hung twice"
    done

    apt_install
    echo "seed $seed: $(head "$PLAN".*) -> $status, $(calls)"
    [ "$status $(calls)" = "$code ${want[*]}" ]
    [ "$(grep -o 'apt-get [a-z]* hung twice' <<<"$output")" = "$said" ]
  done
}
