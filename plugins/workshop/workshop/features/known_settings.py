"""Warns of a setting workshop doesn't know and refuses a wrong limit: docs/reference/config.md."""

import difflib
from collections.abc import Mapping
from typing import Any

from ..launch import amount
from ..pipeline import role_settings, whole

KNOWN = {
    (): {
        "agents", "agents_skip_memory", "backlog", "budget_stop", "chat", "comment_prefix", "dashboards", "design_note", "done_hours", "focus", "github", "herdr_socket", "jira", "live_check", "max_active", "max_load", "max_usd",
        "max_waiting", "operator", "principal", "prompt_minutes", "prose_skill", "prs", "publishers", "quiet_minutes", "reconcile", "repos", "review", "scorers", "stall_minutes", "test_cores", "throttle", "update_checkouts",
    },
    ("repos", "*"): {
        "analysis_deny", "analysis_deny_commands", "analysis_mcp", "auto_approve", "base", "bots", "budget_stop", "ci_pipeline", "commands", "conflict_pipeline", "decisions", "environments", "flaky_checks", "intents",
        "key_files", "label", "max_open_prs", "max_usd", "medium_pipeline", "merge", "merge_together", "needs_labels", "never_holds", "other_comments", "overlap_waits_for", "path", "pipeline", "prepare_pipeline", "profiles", "prose_skill",
        "break_minutes", "qa_minutes", "quarantine_after", "reply_pipeline", "review", "review_pipeline", "scratch", "second_check", "skip_statuses", "source", "sources", "stack", "steers", "sweep_into", "sweeps", "test_runners", "watch",
        "watch_days", "without_me",
    },
    ("operator",): {"act", "daily_usd", "enabled", "follow_ups_usd", "model", "stops_usd"},
}


def check_config(cfg: Mapping[str, Any]) -> str:
    for key in ("max_active", "max_waiting"):
        if not whole(cfg.get(key, 0), 0):
            return f"{key} must be a whole number, 0 or more"
    operator = role_settings(cfg, "operator")
    amounts = {"done_hours": cfg.get("done_hours", 0), "operator.stops_usd": operator.get("stops_usd", 0), "operator.daily_usd": operator.get("daily_usd", 0)}
    wrong = next((name for name, value in amounts.items() if not amount(value)), "")
    return f"{wrong} must be a number, 0 or more" if wrong else ""


def unknown(cfg: Mapping[str, Any]) -> list[str]:
    """A line for each key workshop doesn't know, with the closest one it does."""
    found = _unknown_in(cfg, (), "at the top level")
    for name, repo in cfg.get("repos", {}).items():
        found += _unknown_in(repo, ("repos", "*"), f"in [repos.{_shown(name)}]")
    return found + _unknown_in(role_settings(cfg, "operator"), ("operator",), "in [operator]")


def _unknown_in(table: Mapping[str, Any], level: tuple[str, ...], where: str) -> list[str]:
    found = []
    for key in table.keys():  # a bare loop reads as a table to the scan in test_config_reference.py
        if key not in KNOWN[level]:
            close = difflib.get_close_matches(key.lower(), KNOWN[level], n=1)
            found.append(f"workshop doesn't know `{_shown(key)}` {where}" + (f". Did you mean `{close[0]}`?" if close else ""))
    return found


def _shown(name: str) -> str:
    """The name on one line."""
    return name if name.isprintable() else repr(name)
