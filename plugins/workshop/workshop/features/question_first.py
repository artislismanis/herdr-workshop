"""What a row asks of you, at the top of its detail: question_first.md."""

from ..boardview import FOLD, Line, Span, Standing, plain, rule, wrapped
from ..short import BOARD_ONLY
from .asks import Found

WHOLE = ("lead", "red", "suggestion")  # the kinds whose question holds all there is
BELOW = "Steps, log and cost"


def asked(standing: Standing, ref: tuple[str, str] | None) -> Found | None:
    """The decision of a row, or of the run behind one. A row that waits by itself has none."""
    rows = [row for row in standing.rows if row.asked]
    mine = next((row.asked for row in rows if row.ref == ref), None)
    return mine or next((row.asked for row in rows if row.asked.run and (row.asked.run.repo, row.asked.run.key) == ref), None)


def hung(lead: str, text: str, width: int, style: str = "") -> list[Line]:
    rows = wrapped(text, width - len(lead)) or [plain()]
    return [plain(f"{' ' * len(lead) if n else lead}{row.text}", style) for n, row in enumerate(rows)]


def key_line(keys: list[tuple[str, int]]) -> list[Line]:
    return [Line([span for label, key in keys for span in (Span(f" {label} ", "button", f"key:{key}"), Span(" "))])] if keys else []


def on_the_card(one: Found) -> str:
    """The rows that only the card of the board has, as `decide` can't send them."""
    rows = [label.partition(": ")[0] if command != "apply-edit" else label for card in one.cards[:1] for label, command, _ in card.options if command in BOARD_ONLY]
    return f"The card on `a` also has: {'; '.join(rows)}." if rows else ""


def view(one: Found, about: str, keys: list[tuple[str, int]], rest: list[Line], width: int, unfolded: bool = False, typing: bool = False, placed: list[Line] | None = None) -> list[Line]:
    """The short text, then the rest under a line that opens and folds it. While you are typing that line takes no click, as its key would add a letter."""
    lines: list[Line] = []
    number = f"{one.number or ''}  "
    for n, part in enumerate(one.shorts):
        lines += [plain()] * bool(n) + hung(" " * len(number) if n else number, part.ask, width, "bold")
        lines += wrapped(one.label(part.place), width, "dim")
        lines += [plain()] * bool(part.below()) + [row for line in part.below() for row in wrapped(line, width)]
        lines += [plain()] * bool(part.options)
        for at, text in part.rows():
            lines += hung(f"{'›' if at == part.picked else ' '} {at}. ", text, width, "bold" if at == part.picked else "")
        lines += [plain()] * bool(part.advice()) + [row for line in part.advice() for row in wrapped(line, width)]
    more = [*filter(None, (on_the_card(one), about))]
    lines += [plain()] * bool(more) + [row for line in more for row in wrapped(line, width, "dim")]
    lines += placed or []
    if keys:
        lines += [plain(), *key_line(keys)]
    full = [row for part in one.shorts for line in part.whole for row in wrapped(line, width)]
    below = [*full, *[plain()] * bool(full and rest), *rest]
    if not below:
        return lines
    spans = [*rule(BELOW, width - 9).spans, Span(" f folds " if unfolded else " f opens ", "button")]
    return [*lines, plain(), Line([span._replace(action="" if typing else f"key:{FOLD}") for span in spans]), *(below if unfolded else [])]
