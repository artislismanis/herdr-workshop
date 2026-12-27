#!/usr/bin/env bash
set -eu
# A clone and nothing else: herdr is too old and wt is missing.
. "$(dirname "$(readlink -f "$0")")/../machine.sh"
tools 0.8.0
clone
