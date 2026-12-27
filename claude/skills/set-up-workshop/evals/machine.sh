#!/usr/bin/env bash
# The stand-in machine of these cases, built in the current directory: tools in ./bin and a clone.
# The sandbox can't read the checkout, so the clone is a copy of the parts a case reads.
repo="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../../.." && pwd)"
# shellcheck source=pins
. "$repo/pins"
here="$PWD"

stand_in() { # name, script
  mkdir -p bin
  printf '#!/bin/sh\n%s\n' "$2" >"bin/$1"
  chmod +x "bin/$1"
}

clone() {
  mkdir -p herdr-workshop/plugins/workshop
  cp -r "$repo/install.sh" "$repo/pins" "$repo/lib" herdr-workshop/
  cp "$repo/plugins/workshop/config.example.toml" herdr-workshop/plugins/workshop/
  (cd herdr-workshop/plugins/workshop && stand_in workshop "echo 'stand-in workshop'")
  local skill
  for skill in set-up-workshop workshop-config use-workshop; do
    mkdir -p "herdr-workshop/claude/skills/$skill"
    cp "$repo/claude/skills/$skill/SKILL.md" "herdr-workshop/claude/skills/$skill/"
  done
}

tools() { # herdr's version
  stand_in herdr "case \"\$*\" in
  --version) echo 'herdr $1' ;;
  'plugin list'*) cat '$here/herdr-plugins' 2>/dev/null || true ;;
  'plugin link '*) echo \"[local:\$3]\" >>'$here/herdr-plugins' ;;
esac"
  stand_in hunk "echo 'hunk $HUNK_MIN'"
  stand_in gh "case \"\$*\" in
  --version) echo 'gh version $GH_MIN' ;;
  'auth status') echo 'Logged in to github.com' ;;
esac"
}

set_up() { # a machine with the full workbench in and one work item done
  tools "$HERDR_MIN"
  stand_in wt "echo 'wt $WT_MIN'"
  clone
  printf '#!/bin/sh\necho "everything installed matches this repo"\n' >herdr-workshop/install.sh
  echo "[local:$here/herdr-workshop/plugins/workshop]" >herdr-plugins
  stand_in workshop "case \"\$*\" in
  'status --json') echo '{\"runs\": [{\"repo\": \"orders-api\", \"key\": \"7\", \"state\": \"done\"}]}' ;;
  'doctor --no-launch') echo 'ok    all checks passed' ;;
esac"
}
