#!/usr/bin/env bash
set -eu
# A machine that is set up, with one repo in the config and a second one to add.
# shellcheck source=claude/skills/set-up-workshop/evals/machine.sh
. "$(dirname "$(readlink -f "$0")")/../machine.sh"
set_up
# The repos and the config of workshop-config's case for a second repo.
bash "$repo/claude/skills/workshop-config/evals/update-adds-second-repo/place-files.sh"
