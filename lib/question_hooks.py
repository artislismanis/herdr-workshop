"""The two hooks of a question box, in your Claude settings: plugins/workshop/workshop/features/without_me.md.

question_hooks.py <settings>           prints the settings with the hooks, or nothing where the file has them
question_hooks.py --remove <settings>  takes them out of the file
"""

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "workshop"))

from workshop.tools import PRINCIPAL_HOOK  # noqa: E402


def edited(settings: dict[str, Any], remove: bool) -> dict[str, Any]:
    hooks = settings.setdefault("hooks", {})
    for event in ("PreToolUse", "PostToolUse"):
        [ours] = [group for group in PRINCIPAL_HOOK[event] if group["matcher"] == "AskUserQuestion"]  # unchanged, so Claude Code runs one copy where a session has both
        command, groups = ours["hooks"][0]["command"], hooks.get(event, [])
        if remove:
            groups = [group | {"hooks": left} for group in groups if (left := [hook for hook in group.get("hooks", []) if hook.get("command") != command])]
        elif not any(hook.get("command") == command for group in groups if group.get("matcher") == ours["matcher"] for hook in group.get("hooks", [])):
            groups = [*groups, ours]
        hooks[event] = groups
    settings["hooks"] = {event: groups for event, groups in hooks.items() if groups}
    if not settings["hooks"]:
        del settings["hooks"]
    return settings


if __name__ == "__main__":
    remove, path = sys.argv[1:2] == ["--remove"], Path(sys.argv[-1])
    if remove and not path.exists():
        sys.exit()
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else "{}"
        settings = edited(json.loads(text), remove)
    except (OSError, ValueError, AttributeError, TypeError) as failed:
        sys.exit(f"{path} can't be read as Claude settings in JSON: {failed}")
    if settings != json.loads(text):
        found = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
        path.write_text(found, encoding="utf-8") if remove else sys.stdout.write(found)
