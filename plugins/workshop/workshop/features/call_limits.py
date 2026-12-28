"""The log's line on a slow call to another program: call_limits.md."""

from functools import partial

from .. import shell
from ..events import NUMBER, Event, Field
from ..store import Store


def start(store: Store) -> None:
    shell.SLOW = partial(logged, store)


def logged(store: Store, command: str, seconds: float, limit: float, hit: bool) -> None:
    store.note("workshop", "calls", "slow_call", command=command, seconds=seconds, limit=limit, hit=hit)


EVENTS = {
    "slow_call": Event(
        "2026-12-28",
        "A call to another program that took over half its limit. See features/call_limits.md.",
        {"command": Field("the first two words of the command at most"), "seconds": Field("how long it ran", mark=NUMBER), "limit": Field("its limit in seconds", mark=NUMBER), "hit": Field("true where the limit ended it", mark=NUMBER)},
    )
}
