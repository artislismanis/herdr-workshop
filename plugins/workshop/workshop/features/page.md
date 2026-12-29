# The now and next page

`workshop page` writes one Markdown file and prints its full path. The file is `page.md` in the state folder, `~/.local/state/workshop/`. The Principal reads it before it says that nothing waits on you.

## The six parts

| Part | Name in `page add` | What it holds |
|---|---|---|
| Needs you | `needs-you` | Each [open decision](asks.md) that [you settle](asks.md#who-settles-each-one), with [a step to take](#an-entry-under-needs-you) |
| With the Principal | `principal` | Each open decision that the Principal settles, laid out the same way |
| Coming to you | `coming` | High-risk work items with [a step ahead that needs you](tonight.md#steps-that-need-you). Those with a run come first. The queue follows |
| Done today | `done` | Each merge and each finished analysis since midnight, local time |
| Now | `now` | The runs under way, each with its step |
| Next | `next` | The first ten work items of the queue, in start order. Then a count of the rest |

Each work item has its number and title. The title comes from the run or from the saved backlog. Where neither has one, the page says `title not known`. Titles and added lines go on the page as one line each, with tokens hidden.

## An entry under Needs you

The first line has the entry number, then the work item and its title. A PR with no work item shows its PR number and title instead. The ask comes next, then the step under `Do:`.

A question that names no work item starts with its ask. PR links are on their own line.

`Holds up:` is there where more than this work item waits. A red base and a question with no work item have it too.

The Principal writes a `Holds up:` line for each question. Where that line says more than its work items, the page prints it whole.

The `3` below is the entry number.

| What waits | Step |
|---|---|
| A stop, or a question from the Principal | Send `3 yes` in the chat. With no pick, ask for the options |
| Whether to queue, most gates and a fix that waits to push | Ask in the chat for the question box, then click |
| A merge | Send `Merge 3` in the chat |
| A fix or a reply on your PR, or taking it out of draft | Send in the chat the words under `Do:` |

For a merge or a step on your PR, the Principal can refuse. Then use a desk.

An entry says `Needs a desk` for these:

- A choice that waits for your own key, or a [protected edit](protected_edit.md).
- A talk, a red base, a review or a draft of a run.
- A stop for spend, changed hooks or files a read-only step changed.
- A stop with a broken card, or one that takes no answer.
- A merge with no head commit, or one your config bars for the Principal.
- A gate with more than four questions, or a question with no options.
- A `release` or `after-merge-by-hand` gate with a file of steps. Its entry gives the path.

## What goes under which part

- An open PR can outlast its run, as a draft or out for review. Its merge is under "Coming to you". Once workshop asks you for the merge, it moves to "Needs you".
- The page leaves out a merge that has your go. It leaves out one that the tick makes too.
- "Now" has prepare runs too. It also has runs that wait for a set time or a free slot.
- A run that [waits for data](../../../../docs/reference/board.md#what-waits-but-not-for-you) is under "Now". Its line says what it waits for, how far it is and when the next look is.
- A run that waits on you is under "Needs you".
- The page leaves out a decision with the [owner](asks.md#who-settles-each-one) `none`, as nobody can act on it yet.
- "Done today" can list a PR with no work item. The entry gives the number and title of that PR.

## When it is written

Each [tick](../../../../docs/reference/commands.md#starting-work) that gets to its end writes the file, changed or not. The time on it says when it was written. Facts from the backlog and PRs can be older. A tick that fails leaves the last page. Run `workshop page` to write it at once.

## Add a line

```bash
workshop page add needs-you "upload the export to the shop"
workshop page drop 3
```

`page add` puts a line under the part you name, with a number beside it. `page drop` takes that line off. Both write the page again. The same text added twice to a part is one line.

A line that starts with `<repo>/<key>` is on that work item. It goes once the item merges or closes, with no command. With no run, an item counts as closed once it leaves the saved backlog. The backlog must have listed it since you added the line. `page add` refuses a line on an item that has ended. To keep a line after a merge, start it with other words.

A closed PR takes a line off once the delivery run ends on it. The line stays while that run is under way. It stays for a run you dropped too.

The Principal runs `workshop page` and its `add` and `drop` with no go from you. Run agents are refused all three.

The lines are in `page.json` in the state folder. Where that file can't be read, the page says so and leaves them off. `page add` and `page drop` then refuse and leave the file as it is.

## What it can't see

The page comes from saved files alone and calls no GitHub or Jira:

- A step by hand that no file holds, such as an upload. Add it as a line.
- A merge with no log event, until workshop next reads the PRs. One you made on GitHub can be such a merge. That read takes at most 25 merged PRs of yours and 25 you reviewed. Any past those stay off the page. With no log event, a PR of another person also needs a merge by workshop.
- What [`needs-you --tonight` can't see](tonight.md#what-it-cant-see).
- A work item closed on its tracker while it has a run. It stays on the page until workshop sees that its run or PR has ended.
