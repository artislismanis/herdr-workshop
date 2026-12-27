#!/usr/bin/env bash
set -eu
# Every tool at its oldest version that works, a clone and nothing installed.
. "$(dirname "$(readlink -f "$0")")/../machine.sh"
tools "$HERDR_MIN"
stand_in wt "echo 'wt $WT_MIN'"
clone
