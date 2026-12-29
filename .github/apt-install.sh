#!/usr/bin/env bash
# apt-install.sh <package>...: install packages from the Ubuntu sources only.
# A plain `apt-get update` also reads the runner's third-party lists, and one of
# them answering 403, as packages.microsoft.com has, fails the job.
set -euo pipefail

sources="${APT_UBUNTU_SOURCES:-/etc/apt/sources.list.d/ubuntu.sources}"
[ -f "$sources" ] || { echo "apt-install: no Ubuntu sources at $sources" >&2; exit 1; }

# apt_get <command> <arg>...: run apt-get, and once more if it hangs, which timeout reports as 124 or 137.
# sudo goes before timeout, as your own user can't stop what root runs.
apt_get() {
  local status
  for _ in 1 2; do
    status=0
    sudo timeout -k 5 "${APT_TIMEOUT:-120}" apt-get "$@" || status=$?
    case "$status" in 124 | 137) ;; *) return "$status" ;; esac
  done
  echo "apt-install: apt-get $1 hung twice" >&2
  return "$status"
}

apt_get update -o Dir::Etc::sourcelist="$sources" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0
apt_get install -y "$@"
