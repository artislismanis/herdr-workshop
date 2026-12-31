#!/usr/bin/env bats
# win-bridge's WSL side, with a real server on a spare port and Python as the Windows listener.

setup() {
  load helpers
  export HOME="$BATS_TEST_TMPDIR/home" WIN_BRIDGE_PORT=$((47200 + RANDOM % 500))
  # Anything else on the port, such as hunk's daemon, would answer for our server. Some tests use the two ports above too.
  until free "$WIN_BRIDGE_PORT" 3; do WIN_BRIDGE_PORT=$((47200 + RANDOM % 500)); done
  mkdir -p "$HOME/.config/win-bridge"
  echo sekrit >"$HOME/.config/win-bridge/token"
  echo "'github.com'" >"$HOME/.config/win-bridge/hosts"
  "$REPO_ROOT/bin/win-bridge" serve &
  SERVER=$!
  for _ in $(seq 50); do get /nope 2>/dev/null && break; sleep 0.1; done
}

teardown() {
  [ -z "${SERVER:-}" ] || kill "$SERVER" 2>/dev/null || true
}

# Whether that many ports, from this one up, can be bound.
free() {
  python3 - "$1" "$2" <<'PY'
import socket, sys
for port in range(int(sys.argv[1]), int(sys.argv[1]) + int(sys.argv[2])):
    try:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
    except OSError:
        sys.exit(1)
PY
}

# Prints the status, then the body.
get() {
  python3 - "$1" "${2:-sekrit}" <<'PY'
import sys, urllib.request, urllib.error
req = urllib.request.Request(f"http://127.0.0.1:{__import__('os').environ['WIN_BRIDGE_PORT']}{sys.argv[1]}", headers={"X-Token": sys.argv[2]})
try:
    with urllib.request.urlopen(req, timeout=40) as r:
        print(r.status); print(r.read().decode())
except urllib.error.HTTPError as e:
    print(e.code)
PY
}

listen() {
  mkdir -p "$HOME/.local/state/win-bridge"
  touch "$HOME/.local/state/win-bridge/seen"
}

@test "with nobody listening a link isn't taken, so open-link can copy it instead" {
  run "$REPO_ROOT/bin/win-bridge" open https://github.com/a/b/pull/1
  [ "$status" -eq 1 ]
  run "$REPO_ROOT/bin/win-bridge" status
  [ "$status" -eq 1 ]
}

@test "a listening Windows gets the link once" {
  listen
  run "$REPO_ROOT/bin/win-bridge" open https://github.com/a/b/pull/1
  [ "$status" -eq 0 ]
  run get /next
  [ "${lines[0]}" = 200 ]
  [[ "${lines[1]}" == *'"kind": "open"'*'"url": "https://github.com/a/b/pull/1"'* ]]
  [ -z "$(ls "$HOME/.local/state/win-bridge/queue")" ]
}

@test "only https links are taken" {
  listen
  run "$REPO_ROOT/bin/win-bridge" open file:///etc/passwd
  [ "$status" -eq 2 ]
}

@test "the wrong token gets nothing" {
  listen
  "$REPO_ROOT/bin/win-bridge" open https://github.com/a
  run get /next wrong
  [ "${lines[0]}" = 403 ]
  [ -n "$(ls "$HOME/.local/state/win-bridge/queue")" ]
}

@test "a stale link isn't opened" {
  listen
  mkdir -p "$HOME/.local/state/win-bridge/queue"
  echo '{"kind": "open", "url": "https://github.com/a", "at": 1}' >"$HOME/.local/state/win-bridge/queue/1.json"
  "$REPO_ROOT/bin/win-bridge" toast "Workshop: x ready" "see https://github.com/a/b/pull/2 now"
  run get /next
  [[ "${lines[1]}" == *'"kind": "toast"'*'"url": "https://github.com/a/b/pull/2"'* ]]
}

@test "the listener comes filled in, and only with the token" {
  run get /listener.ps1
  [ "${lines[0]}" = 200 ]
  [[ "$output" == *"\$Port = $WIN_BRIDGE_PORT"* ]]
  [[ "$output" == *"\$Token = 'sekrit'"* ]]
  [[ "$output" == *"\$Hosts = @('github.com')"* ]]
  run get /listener.ps1 wrong
  [ "${lines[0]}" = 403 ]
}

@test "the listener fetches no script: its one web request is the poll" {
  ps1="$REPO_ROOT/bin/win-bridge-listener.ps1"
  run grep -E 'X-Listener|\$Version|listener\.ps1|ReleaseMutex|-OutFile' "$ps1"
  [ "$status" -eq 1 ]
  requests="$(grep -iwE 'Invoke-WebRequest|Invoke-RestMethod|iwr|irm|curl|wget|WebClient|HttpClient' "$ps1")"
  [ "$(wc -l <<<"$requests")" -eq 1 ]
  [[ "$requests" == *'/next"'* ]]
}

@test "a poll sends no word of which listener is current" {
  listen
  "$REPO_ROOT/bin/win-bridge" open https://github.com/a/b/pull/1
  python3 - <<'PY'
import os, urllib.request
req = urllib.request.Request(f"http://127.0.0.1:{os.environ['WIN_BRIDGE_PORT']}/next", headers={"X-Token": "sekrit"})
with urllib.request.urlopen(req, timeout=40) as r:
    assert r.status == 200 and "X-Listener" not in r.headers, r.headers
PY
}

# The served listener's line of hosts, with the hosts file holding $1.
served_hosts() {
  printf '%s' "$1" >"$HOME/.config/win-bridge/hosts"
  get /listener.ps1 | grep '^\$Hosts = '
}

@test "a hosts file edited to run code puts none of it in the listener, and keeps the good hosts" {
  [ "$(served_hosts "'github.com'); calc; @('x'")" = '$Hosts = @()' ]
  run get /listener.ps1
  [[ "$output" != *calc* ]]
  [ "$(served_hosts "'github.com', 'a'); calc; @('x', 'example.com'")" = "\$Hosts = @('github.com', 'example.com')" ]
}

@test "a hosts file from an older set-up gives both hosts, and an empty one gives none" {
  [ "$(served_hosts "'github.com', 'example.com'")" = "\$Hosts = @('github.com', 'example.com')" ]
  [ "$(served_hosts "")" = '$Hosts = @()' ]
}

# Writes $BATS_TEST_TMPDIR/hosts.py: served() gives what the listener has between the brackets of $Hosts.
hosts_helper() {
  cat >"$BATS_TEST_TMPDIR/hosts.py" <<'PY'
import os, pathlib, random, re, subprocess, urllib.request
SAVED = pathlib.Path.home() / ".config/win-bridge/hosts"
NAME = r"[A-Za-z0-9.-]+"

def fetch():
    req = urllib.request.Request(f"http://127.0.0.1:{os.environ['WIN_BRIDGE_PORT']}/listener.ps1", headers={"X-Token": "sekrit"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()

SAVED.write_text("")
BEFORE, AFTER = fetch().split("$Hosts = @()")

def served():
    script, start = fetch(), BEFORE + "$Hosts = @("
    assert script.startswith(start) and script.endswith(")" + AFTER), script
    return script[len(start):-len(")" + AFTER)]
PY
}

@test "whatever the hosts file holds, each host in the listener is a plain name" {
  hosts_helper
  PYTHONPATH="$BATS_TEST_TMPDIR" python3 - <<'PY'
from hosts import *
pick, filled = random.Random(1486), 0
parts = ["github.com", "'a-1.b', ", "calc", "'", '"', ",", ", ", " ", "\n", ";", "(", ")", "$", "@", "_", "`", "é"]
for _ in range(400):
    SAVED.write_text(text := "".join(pick.choices(parts, k=pick.randint(0, 12))))
    got = served()
    assert re.fullmatch(f"(?:'{NAME}'(?:, '{NAME}')*)?", got), (text, got)
    filled += bool(got)
assert filled > 40, filled
PY
}

@test "the hosts setup saves come back in the listener, in the same order" {
  stub_systemctl
  hosts_helper
  PYTHONPATH="$BATS_TEST_TMPDIR" python3 - "$REPO_ROOT/bin/win-bridge" <<'PY'
import sys
from hosts import *
pick = random.Random(1486)
names = ["github.com", "example.com", "a-1.b", "Jira.Example.ORG", "localhost", "bad host", "x'); calc", "a,b", ""]
for _ in range(30):
    asked = pick.sample(names, pick.randint(1, 5))
    subprocess.run([sys.argv[1], "setup", *asked], check=True, capture_output=True)
    want = ", ".join(f"'{n}'" for n in asked if re.fullmatch(NAME, n))
    assert (SAVED.read_text(), served()) == (want, want), asked
PY
}

@test "each name setup is given is either listed or warned about, never both" {
  stub_systemctl
  python3 - "$REPO_ROOT/bin/win-bridge" <<'PY'
import random, re, subprocess, sys
pick, seen = random.Random(1500), set()
names = ["github.com", "a-1.b", "example.com.", "none", "", "bad_host.example", "https://example.com/a", "*.example.com", "example.com:443", "bad host", "é.example", "x'); calc", "a,b", "two\nlines"]
chars = "ab1.-_*:/ ,'é"
for _ in range(30):
    asked = pick.sample(names, pick.randint(1, 6)) + ["".join(pick.choices(chars, k=pick.randint(1, 6))) for _ in range(3)]
    done = subprocess.run([sys.argv[1], "setup", *asked], check=True, capture_output=True, text=True)
    plain = [n for n in asked if re.fullmatch(r"[A-Za-z0-9.-]+", n)]
    line = next(line for line in done.stdout.splitlines() if "Links open on: " in line)
    listed = line.split("Links open on: ")[1].removesuffix(".")
    assert listed == (", ".join(plain) or "none"), (asked, line)
    warned = [w for w in done.stderr.splitlines() if w.startswith("Left out ")]
    for name in asked:
        assert any(w.startswith(f"Left out {name!r}: ") for w in warned) == (name not in plain), (name, warned)
    seen.add(bool(plain))
assert True in seen, seen
PY
}

@test "setup says why it left each name out, and links open on none when all are" {
  stub_systemctl
  run "$REPO_ROOT/bin/win-bridge" setup https://example.com/a '*.example.com' example.com:443 bad_host.example 'bad host' ''
  [ "$status" -eq 0 ]
  [[ "$output" == *"Links open on: none."* ]]
  [[ "$output" == *"Left out 'https://example.com/a': a URL or a path"* ]]
  [[ "$output" == *"Left out '*.example.com': a wildcard"* ]]
  [[ "$output" == *"Left out 'example.com:443': a port or a colon"* ]]
  [[ "$output" == *"Left out 'bad_host.example': it has an underscore"* ]]
  [[ "$output" == *"Left out 'bad host': only letters, digits, dots and hyphens"* ]]
  [[ "$output" == *"Left out '': it is empty"* ]]
  [ -z "$(cat "$HOME/.config/win-bridge/hosts")" ]
}

@test "setup warns about a Jira host it can't save, when no name is given" {
  stub_systemctl
  mkdir -p "$HOME/.config/workshop"
  printf '[jira]\nbase_url = "https://bad_host.example/jira"\n' >"$HOME/.config/workshop/config.toml"
  run "$REPO_ROOT/bin/win-bridge" setup
  [ "$status" -eq 0 ]
  [[ "$output" == *"Links open on: github.com."* ]]
  [[ "$output" == *"Left out 'bad_host.example': it has an underscore"* ]]
}

# A herdr that lists two workspaces and records what it's asked to focus.
stub_herdr() {
  mkdir -p "$HOME/.local/bin"
  cat >"$HOME/.local/bin/herdr" <<'SH'
#!/usr/bin/env bash
case "$1 $2" in
  "workspace list") echo '{"result": {"workspaces": [{"workspace_id": "w1", "label": "workshop"}, {"workspace_id": "w2", "label": "pr-7"}, {"workspace_id": "w3", "label": "50"}, {"workspace_id": "w4", "label": "50"}]}}' ;;
  "workspace focus") echo "$3" >"$HOME/focused" ;;
esac
SH
  chmod +x "$HOME/.local/bin/herdr"
}

focus_after() {
  listen
  "$REPO_ROOT/bin/win-bridge" toast "$@"
  run get /next
  id=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("focus", ""))' "${lines[1]}")
  [[ "${lines[1]}" != *'"where"'* ]]
  run get "/focus?id=$id"
}

@test "a click on herdr's own toast goes to the workspace it names" {
  stub_herdr
  focus_after "claude finished" "pr-7 · 10"
  [ "$(cat "$HOME/focused")" = w2 ]
  [ "${lines[1]}" = "$(hostname): pr-7" ]
}

@test "a click on workshop's toast goes to the run's workspace" {
  stub_herdr
  focus_after "Workshop: pr-7 needs you" "Your turn on review"
  [ "$(cat "$HOME/focused")" = w2 ]
}

@test "a workspace two runs share sends the click to the board instead" {
  stub_herdr
  focus_after "Workshop: 50 ready" "It's open in hunk"
  [ "$(cat "$HOME/focused")" = w1 ]
  [ "${lines[1]}" = "$(hostname): workshop" ]
}

@test "an id the bridge didn't hand out focuses nothing" {
  stub_herdr
  run get "/focus?id=made-up"
  [ "${lines[0]}" = 200 ]
  [ -z "${lines[1]:-}" ]
  [ ! -e "$HOME/focused" ]
}

@test "the click handler comes filled in, and only with the token" {
  run get /go.ps1
  [ "${lines[0]}" = 200 ]
  [[ "$output" == *"127.0.0.1:$WIN_BRIDGE_PORT/focus"* ]]
  [[ "$output" == *"'X-Token' = 'sekrit'"* ]]
  run get /go.ps1 wrong
  [ "${lines[0]}" = 403 ]
}

@test "herdr's own window title is what the click looks for" {
  stub_herdr
  mkdir -p "$HOME/.config/herdr"
  printf '[ui]\nwindow_title = "herdr {workspace}"\n' >"$HOME/.config/herdr/config.toml"
  focus_after "claude finished" "pr-7 · 10"
  [ "${lines[1]}" = "herdr pr-7" ]
}

@test "a tab named herdr, then the distro's name, are the next guesses at herdr's tab" {
  stub_herdr
  echo TestEnv >"$HOME/.config/win-bridge/distro"
  focus_after "claude finished" "pr-7 · 10"
  [ "${lines[1]}" = "$(hostname): pr-7" ]
  [ "${lines[2]}" = herdr ]
  [ "${lines[3]}" = TestEnv ]
}

@test "setup prints the listener task and, in a distro, the keep-alive task for it" {
  stub_systemctl
  run env WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  [[ "$output" == *"Register-ScheduledTask -TaskName win-bridge"* ]]
  [[ "$output" == *"--headless wsl.exe -d TestEnv --exec sleep infinity"* ]]
  [[ "$output" == *"-TaskName WSL-KeepAlive-TestEnv"* ]]
  [[ "$output" != *"@"[A-Z]*"@"* ]]
  [ "$(grep -c -- '-User $env:USERNAME)' <<<"$output")" -eq 2 ]
  [ "$(cat "$HOME/.config/win-bridge/distro")" = TestEnv ]
  grep -qx "Environment=WIN_BRIDGE_PORT=$WIN_BRIDGE_PORT" "$HOME/.config/systemd/user/win-bridge.service"
}

@test "setup stops a listener already running for this distro before it starts the new one" {
  stub_systemctl
  run env WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  stop=$(grep -n 'Stop-Process' <<<"$output" | cut -d: -f1)
  start=$(grep -n 'Start-ScheduledTask -TaskName win-bridge' <<<"$output" | cut -d: -f1)
  [ -n "$stop" ]
  [ "$stop" -lt "$start" ]
  grep 'Stop-Process' <<<"$output" | grep -qF 'win-bridge\TestEnv\listener.ps1'
}

@test "setup's text fetches both scripts into one folder, before it swaps the listener" {
  stub_systemctl
  run env WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  for script in listener go; do
    grep -qF "/$script.ps1 -Headers @{'X-Token'='sekrit'} -OutFile \"\$d\\$script.ps1\"" <<<"$output"
  done
  order="$(grep -oE '/(listener|go)\.ps1 |Stop-Process|Start-ScheduledTask -TaskName win-bridge' <<<"$output")"
  [ "$order" = $'/listener.ps1 \n/go.ps1 \nStop-Process\nStart-ScheduledTask -TaskName win-bridge' ]
}

@test "setup's steps are numbered, and say which run in PowerShell and which in WSL" {
  stub_systemctl
  run env WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  [[ "$output" == *"1 of 3 · In Windows PowerShell: links and toasts"* ]]
  [[ "$output" == *"2 of 3 · In Windows PowerShell: keep TestEnv running"* ]]
  [[ "$output" == *"3 of 3 · In WSL: herdr's notifications"* ]]
}

@test "setup refuses a WIN_BRIDGE_PORT another distro's win-bridge holds" {
  stub_systemctl
  # All distros share one network: a second server there answers with its own token.
  other="$BATS_TEST_TMPDIR/other" port=$((WIN_BRIDGE_PORT + 1))
  mkdir -p "$other/.config/win-bridge"
  echo theirs >"$other/.config/win-bridge/token"
  HOME="$other" WIN_BRIDGE_PORT=$port "$REPO_ROOT/bin/win-bridge" serve &
  theirs=$!
  for _ in $(seq 50); do WIN_BRIDGE_PORT=$port get /nope theirs 2>/dev/null | grep -q 404 && break; sleep 0.1; done
  run env WIN_BRIDGE_PORT=$port "$REPO_ROOT/bin/win-bridge" setup github.com
  [ -z "${theirs:-}" ] || kill "$theirs" 2>/dev/null || true
  [ "$status" -eq 1 ]
  [[ "$output" == *"Port $port is taken by another distro's win-bridge"* ]]
  [[ "$output" != *"Register-ScheduledTask"* ]]
}

@test "setup carries on past a port that answers with garbage" {
  stub_systemctl
  # An echo reads back like a connect to a free port that reached itself: the request, where HTTP should be.
  port=$((WIN_BRIDGE_PORT + 1))
  python3 - "$port" <<'PY' &
import socketserver, sys
class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.sendall(self.request.recv(65536))
socketserver.ThreadingTCPServer.allow_reuse_address = True
socketserver.ThreadingTCPServer.daemon_threads = True
socketserver.ThreadingTCPServer(("127.0.0.1", int(sys.argv[1])), Echo).serve_forever()
PY
  echo_server=$!
  for _ in $(seq 50); do free "$port" 1 || break; sleep 0.1; done
  run env WIN_BRIDGE_PORT=$port "$REPO_ROOT/bin/win-bridge" setup github.com
  [ -z "${echo_server:-}" ] || kill "$echo_server" 2>/dev/null || true
  [ "$status" -eq 0 ]
  [[ "$output" == *"On, port $port"* ]]
  [[ "$output" != *"Traceback"* ]]
  [[ "$output" != *"BadStatusLine"* ]]
}

unit_port() { sed -n 's/^Environment=WIN_BRIDGE_PORT=//p' "$HOME/.config/systemd/user/win-bridge.service"; }

@test "each distro gets its own port, folder, task and click link, and keeps the port on a re-run" {
  stub_systemctl
  run env -u WIN_BRIDGE_PORT WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  port="$(unit_port)"
  [ "$port" -ge 47200 ] && [ "$port" -lt 48000 ]
  [[ "$output" == *'$env:LOCALAPPDATA\win-bridge\TestEnv'* ]]
  [[ "$output" == *"-TaskName win-bridge-TestEnv"* ]]
  [[ "$output" == *"http://127.0.0.1:$port/listener.ps1"* ]]
  [[ "$output" == *"Classes\win-bridge-$port"* ]]
  # Linux can lend any port in its outgoing range to a connection, setup's own included, so the re-run keeps one below it.
  read -r port _ </proc/sys/net/ipv4/ip_local_port_range
  until free "$((port -= 1))" 1; do :; done
  sed -i "s/^Environment=WIN_BRIDGE_PORT=.*/Environment=WIN_BRIDGE_PORT=$port/" "$HOME/.config/systemd/user/win-bridge.service"
  run env -u WIN_BRIDGE_PORT WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ "$status" -eq 0 ]
  [ "$(unit_port)" = "$port" ]
}

@test "a re-run moves off a port another distro has taken since" {
  stub_systemctl
  other="$BATS_TEST_TMPDIR/other" port=$((WIN_BRIDGE_PORT + 2))
  mkdir -p "$other/.config/win-bridge" "$HOME/.config/systemd/user"
  echo theirs >"$other/.config/win-bridge/token"
  HOME="$other" WIN_BRIDGE_PORT=$port "$REPO_ROOT/bin/win-bridge" serve &
  theirs=$!
  for _ in $(seq 50); do WIN_BRIDGE_PORT=$port get /nope theirs 2>/dev/null | grep -q 404 && break; sleep 0.1; done
  echo "Environment=WIN_BRIDGE_PORT=$port" >"$HOME/.config/systemd/user/win-bridge.service"
  run env -u WIN_BRIDGE_PORT WSL_DISTRO_NAME=TestEnv "$REPO_ROOT/bin/win-bridge" setup github.com
  [ -z "${theirs:-}" ] || kill "$theirs" 2>/dev/null || true
  [ "$status" -eq 0 ]
  [ "$(unit_port)" != "$port" ]
}

@test "the listener's click link is per port, so clicks go back to their own distro" {
  run get /listener.ps1
  [[ "$output" == *"Classes\win-bridge-\$Port"* ]]
  [[ "$output" == *'win-bridge-${Port}:go?id='* ]]
}
