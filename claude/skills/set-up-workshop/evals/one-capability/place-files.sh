#!/usr/bin/env bash
set -eu
# A machine that is set up.
. "$(dirname "$(readlink -f "$0")")/../machine.sh"
set_up
