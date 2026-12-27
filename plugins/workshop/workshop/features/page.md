# The now and next page

`workshop page` writes one Markdown file and prints its full path. The file is `page.md` in the state folder, `~/.local/state/workshop/`. The Principal reads it before it says that nothing waits on you.

## The five parts

| Part | Name in `page add` | What it holds |
|---|---|---|
| Needs you | `needs-you` | Each [open decision](asks.md) but the drafts of follow-ups, with what to do and where |
| Coming to you | `coming` | High-risk work items with [a step ahead that needs you](tonight.md#steps-that-need-you). Those with a run come first. The queue follows |
| Done today | `done` | Each merge and each finished analysis since midnight, local time |
| Now | `now` | The runs under way, each with its step |
| Next | `next` | The first ten work items of the queue, in start order. Then a count of the rest |

Each work item has its number and title. The title comes from the run or from the saved backlog. Where neither has one, the page says `title not known`. Titles and added lines go on the page as one line each, with tokens hidden.

## What goes under which part

- A `release` or `after-merge-by-hand` gate has steps to do by hand. "Needs you" gives the path of their file.
- An open PR can outlast its run, as a draft or out for review. Its merge is under "Coming to you". Once workshop asks you for the merge, it moves to "Needs you".
- The page leaves out a merge that has your go. It leaves out one that the tick makes too.
- "Now" has prepare runs too. It also has runs that wait for a set time or a free slot.
- A run that [waits for data](../../../../docs/reference/board.md#what-waits-but-not-for-you) is under "Now". Its line says what it waits for, how far it is and when the next look is.
- A run that waits on you is under "Needs you".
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
