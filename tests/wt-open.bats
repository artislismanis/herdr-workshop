#!/usr/bin/env bats
# wt-open with stub herdr and wt over a real git repo.

load helpers

setup() {
  export HOME="$BATS_TEST_TMPDIR/home"
  REPO="$BATS_TEST_TMPDIR/repo"
  mkdir -p "$HOME/.local/bin"
  git init -q -b main "$REPO"
  git -C "$REPO" commit -q --allow-empty -m init
  REPO="$(git -C "$REPO" rev-parse --show-toplevel)"
  export REPO LOG="$BATS_TEST_TMPDIR/log" WT_RC=0 HERDR_ENV=1
  cd "$REPO"
  cat >"$HOME/.local/bin/herdr" <<'STUB'
#!/bin/bash
case "$1 $2" in
  "worktree list") cat <<JSON
{"result":{"source":{"repo_root":"$REPO"},"worktrees":[
{"branch":"feat","open_workspace_id":"w2","path":"$REPO-feat"}]}}
JSON
  ;;
  "worktree open") echo "herdr $*" >>"$LOG" ;;
  "workspace close") echo "close $3" >>"$LOG" ;;
esac
STUB
  # Like wt switch: --create fails for a branch that exists, and prints JSON.
  cat >"$HOME/.local/bin/wt" <<'STUB'
#!/bin/bash
echo "wt $*" >>"$LOG"
[ "$WT_RC" -eq 0 ] || exit "$WT_RC"
[ "$1" = remove ] && exit 0
branch="$2"
if [ "$2" = --create ]; then branch="$3"; git branch "$branch" || exit 2; fi
printf '{"action":"x","branch":"%s","path":"%s-%s"}\n' "${branch#pr:}" "$REPO" "${branch#pr:}"
STUB
  # CROSS is what gh says of isCrossRepository. Empty is a failed call.
  export CROSS=false
  cat >"$HOME/.local/bin/gh" <<'STUB'
#!/bin/bash
echo "gh $*" >>"$LOG"
[ -n "$CROSS" ] || { echo "gh: no answer" >&2; exit 1; }
echo "$CROSS"
STUB
  chmod +x "$HOME/.local/bin/herdr" "$HOME/.local/bin/wt" "$HOME/.local/bin/gh"
}

@test "a branch runs wt switch --create, then opens the worktree under the repo" {
  run "$REPO_ROOT/bin/wt-open" feat
  [ "$status" -eq 0 ]
  [ "$(head -1 "$LOG")" = "wt switch --create feat --no-cd --format=json" ]
  ! grep -q '^gh' "$LOG"
  [[ "$output" != *"set-up"* ]]
  [ "$(tail -1 "$LOG")" = "herdr worktree open --cwd $REPO --path $REPO-feat --label feat --no-focus" ]
}

@test "pr:N of a branch of the repo gets the full set-up and prints no line about it" {
  run --separate-stderr "$REPO_ROOT/bin/wt-open" pr:7
  [ "$status" -eq 0 ]
  [ "$(head -1 "$LOG")" = "gh pr view 7 --json isCrossRepository --jq .isCrossRepository" ]
  grep -qx "wt switch pr:7 --no-cd --format=json" "$LOG"
  grep -q -- "--path $REPO-7 " "$LOG"
  [ -z "$stderr" ]
}

@test "pr:N of a fork leaves the set-up out and prints the command for it" {
  CROSS=true run --separate-stderr "$REPO_ROOT/bin/wt-open" pr:7
  [ "$status" -eq 0 ]
  grep -qx "wt switch pr:7 --no-cd --no-hooks --format=json" "$LOG"
  [ "$stderr" = "wt-open: set-up left out. To run it: wt -C $REPO-7 hook pre-start" ]
  [ "$output" = "$REPO-7" ]
}

@test "pr:N leaves the set-up out where gh gives no answer" {
  CROSS= run --separate-stderr "$REPO_ROOT/bin/wt-open" pr:7
  [ "$status" -eq 0 ]
  grep -qx "wt switch pr:7 --no-cd --no-hooks --format=json" "$LOG"
  [ "${stderr_lines[-1]}" = "wt-open: set-up left out. To run it: wt -C $REPO-7 hook pre-start" ]
}

@test "the line for a fork prints without HERDR_ENV" {
  unset HERDR_ENV
  CROSS=true run --separate-stderr "$REPO_ROOT/bin/wt-open" pr:7
  [ "$status" -eq 0 ]
  [ "$stderr" = "wt-open: set-up left out. To run it: wt -C $REPO-7 hook pre-start" ]
  [ -z "$output" ]
}

@test "a second run opens the same worktree" {
  "$REPO_ROOT/bin/wt-open" feat
  run "$REPO_ROOT/bin/wt-open" feat
  [ "$status" -eq 0 ]
  [ "$(grep -c '^herdr worktree open' "$LOG")" -eq 2 ]
  [ "$(grep '^herdr' "$LOG" | sort -u | wc -l)" -eq 1 ]
}

@test "without HERDR_ENV only wt runs" {
  unset HERDR_ENV
  run "$REPO_ROOT/bin/wt-open" feat
  [ "$status" -eq 0 ]
  ! grep -q '^herdr' "$LOG"
}

@test "a failed wt keeps its exit code and opens nothing" {
  WT_RC=3 run "$REPO_ROOT/bin/wt-open" feat
  [ "$status" -eq 3 ]
  ! grep -q '^herdr' "$LOG"
}

@test "no argument or an option is refused" {
  run "$REPO_ROOT/bin/wt-open"
  [ "$status" -eq 2 ]
  run "$REPO_ROOT/bin/wt-open" --bogus
  [ "$status" -eq 2 ]
}

@test "--rm removes the worktree from the repo root, then closes its workspace" {
  run "$REPO_ROOT/bin/wt-open" --rm feat
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "wt remove --foreground -C $REPO feat
close w2" ]
}

@test "--rm keeps the workspace when wt remove fails" {
  WT_RC=1 run "$REPO_ROOT/bin/wt-open" --rm feat
  [ "$status" -eq 1 ]
  ! grep -q '^close' "$LOG"
}

@test "--rm without HERDR_ENV only runs wt remove" {
  unset HERDR_ENV
  run "$REPO_ROOT/bin/wt-open" --rm feat
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "wt remove --foreground feat" ]
}
