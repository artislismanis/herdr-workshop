"""Whether the files of a commit on a base already passed on the PR it came from: features/install.md, "A proven commit"."""

from .engine_base import PASSED_CHECKS, STOPS, unproven_by
from .tools import RUN_ID, Tools, ran_for

PROVEN, WAITED = "proven", "waited"  # as an install prints it and `merged_by_tick` logs it
DIFFERS = "differs"  # the files are not those of the PR, which no later read can change
NOT_ENDED = ("REQUESTED", "QUEUED", "IN_PROGRESS", "WAITING", "PENDING", "EXPECTED")  # of a check run or a commit status


def of_tip(tools: Tools, repo: str, branch: str, sha: str) -> str:
    """PROVEN, DIFFERS, or blank for any other no, which a later read can turn. The caller reads the checks on the commit itself, as none may be red."""
    try:
        found = tools.merged_as(repo, sha)
        if not found or not all(isinstance(found[part], str) and found[part] for part in ("tree", "head", "head_tree")):
            return ""
        if found["tree"] != found["head_tree"]:
            return DIFFERS
        if any(check["state"] not in (*PASSED_CHECKS, *NOT_ENDED) for check in found["checks"]):
            return ""
        if not (required := set(tools.required_checks(found["url"], branch))) or unproven_by(found["checks"], required):
            return ""
        runs = tools.runs_on(repo, found["head"]) or {}
        passed = {check["name"] for check in found["checks"] if check["state"] == "SUCCESS" and (match := RUN_ID.search(check["link"])) and ran_for(runs.get(match[1], {}), found["number"])}
        return PROVEN if required <= passed else ""
    except (*STOPS, LookupError, TypeError, AttributeError) as unread:  # a failed read, or an answer of the wrong shape, proves nothing
        print(f"proven: {sha[:7]} waits for its checks, as its PR can't be read: {unread!r}")
        return ""
