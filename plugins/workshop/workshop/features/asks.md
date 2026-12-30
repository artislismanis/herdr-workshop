## The list of open decisions

`workshop needs-you` lists each decision that waits for you, each with a number and a title. The title has 12 words at most. Each entry is [the short text](question_first.md#the-short-text) of its decision, with its options. `--json` gives the same under `decisions`. A stop with several questions has each one under `questions`. At a gate, `background` holds [what the change does](question_guard.md#the-background-of-a-gate). At a `release` gate it also holds the steps to do by hand.

The list holds these:

- A stopped run, a gate or a run that waits for a talk
- A draft to review or post
- Your own PR that is ready to merge, and a merge go that was dropped
- Your own PR that the tick marked ready, then left to the Principal
- Your own PR whose merge you cancelled
- Your own PR held for a [key file](key_files.md), even a draft
- A question from the Principal
- [A suggestion from a comment](other_comments.md), for you to take or leave
- [Whether to queue a work item](gate_pick.md#a-work-item-that-is-being-planned), once a pick settles its design
- A red base, someone else's PR to review, and a PR of yours to fix, respond to or take out of draft

Follow-up work items the Operator drafted aren't on it. `workshop follow-ups` lists those that wait, and takes `file` or `skip` with their own numbers.

A PR to fix, respond to or take out of draft gets no second entry to merge it. Where your merge go on it was dropped, `why_now` says so.

A PR can [clash with another open one](merge_clash.md). `why_now` then says so on each entry for that PR. A run that lists the PR to merge says so too.

The ones that hold up the most work items come first. A snoozed one comes last, and so does one that [merges by itself](merge_by_tick.md#where-the-board-lists-it) or is on [hold](hold.md). A tie goes by the type of row, then age. `--json` lists the work items under `holds`, each as `<repo>/<key>`.

A decision holds up these:

- Its own work item
- Each run that waits on it, by a file hold or a stack
- Each later part of its split design that has no run yet
- For a question from the Principal, the work items it names and those that wait on them

A work item whose PR has merged or closed does not count. Nor does one whose run workshop dropped because someone closed the work item.

### When a number changes

A number stands for a decision as it read when it got that number. A new stop gets a new number. So does an open decision when one of these changes:

- The question, a reason, the background or an option.
- The title of the work item or the PR.
- The commit of a PR that is ready to merge.

These change no number: the age, the owner, what waits on it or a clash with another PR. A decision with a new number keeps its age, its place and its snooze. `events.jsonl` gets a `renumbered` line with the old number, the new one and what changed.

A number closes when its decision changes or leaves the list. Until another decision gets it, `workshop decide` with a closed number sends nothing. The refusal says what the number stood for.

Where the decision still waits, the refusal gives its new number and title. A number can also move to another decision while `workshop decide` reads the list. The command sends nothing then too.

`workshop decide` also sends nothing where workshop can't read the list or an entry in it. The next read can give the numbers out in another order. `workshop needs-you` has the new ones.

Numbers run to 999, then start at 1 again. Workshop first gives out the free numbers that never closed. After those, it picks the one closed longest ago.

A changed decision never gets back a number it had. With no other free, its new number goes past 999. A run or a PR that comes back skips its old numbers too. That ends once another decision gets its last one.

[What each number means](typed_go.md#what-each-number-means) has the other numbers you can meet.

## Who settles each one

`--json` gives each decision an `owner` of `person`, `principal` or `none`, with `owner_why`. The board, the page, the reminders and `workshop status` read the same owner.

`none` means nobody can act yet. The item is on hold, or its merge waits for a turn, checks or a conflict fix. A merge you cancelled waits while a fix, reply or review runs on its PR. So does one whose go was dropped. Neither waits while the PR is a draft for your review. You own the rest unless a session runs in the `principal` folder of the state folder. One session record that can't be read means no chat.

With a chat, the Principal gets these, unless a case below makes one yours:

- A stop with the [reason code](../../../../docs/reference/run-files.md#the-reason-code-of-a-stop) `failed`, `broken`, `report`, `denied`, `files`, `base`, `usage`, `github`, `question`, `rounds`, `conflict` or `fresh-read`
- A `rule` stop for lockfiles that workshop put back, or a `changed` stop after files changed under a proof run
- A PR to merge where [`without_me`](without_me.md) allows that PR and each open one below it
- A gate it can [settle with proof](release_steps.md#the-principal-settles-a-gate)

Every other decision is yours, such as any other gate, a missed aim or a protected edit. So is a page to publish, or a push that waits for your yes. So is an offer to approve and merge, or an `ai-review` out of rounds above `medium` or unrated risk. So is a stop for a pane prompt, a login, your call, unmerged commits, a half-applied edit or a branch an agent couldn't move onto the PR below it.

A merge is yours where it failed, you cancelled it or your go was dropped. So is one with no rating, an unfinished run, a hold or a second check against it. The same goes for a `security` step passed by hand, a PR held for a [key file](key_files.md) or a decision that names it.

## Answering by number

`workshop decide <number> <choice>` sends what the board sends for that choice. What it takes depends on the entry:

| Entry | Choices |
|---|---|
| A stopped run or a gate | `yes` for the recommendation, the number of an option, `talk` or your own words |
| A stop with several questions | `talk`, your own words, or `yes` if each question has a recommendation. The entry gives each one |
| A run that waits for a talk | `talk` or `yes` |
| A merge | `yes` or `1`. If the list lacks the head commit, `decide` merges nothing. Give `1` where there is no recommendation. There are five such cases: a cancelled merge, a dropped go, a PR its second check holds, a PR with a key file and a ready PR the tick left to the Principal. `why_now` gives the reason |
| A question from the Principal | `yes`, a number, `talk` or your own words |
| Whether to queue a work item | `yes` or `1` queues the work item. `no` or `2` leaves it at `designed` |
| A suggestion from a comment | `yes` or `1` adds it, and a Claude session needs [your click](other_comments.md#only-your-yes-adds-a-sum-up). `no` or `2` leaves it out |
| A `red`, `review`, `fix`, `respond` or `ready` entry | None. `decide` sends nothing and names the key or command to use |

A card at a gate can name the option [the plan is built on](gate_pick.md). Each label then says what its pick does.

You can type the label of an option in place of its number, with or without that text. `talk it through` counts as `talk`. At a gate, words that name no option reject it, apart from `yes` and `talk`. `decide` refuses words such as "approve the plan". It knows a list of them, so check how you phrase a change. For `Drop it` or a send back, it names the command to run.

Your words can fit two options that send different things. At a gate, `decide` then refuses them: see [How typed words pick an option](../../../../docs/reference/commands.md#how-typed-words-pick-an-option).

On a question from the Principal, `decide` records such words as you typed them. It does the same with words that name no option. But `yes` in any case and with any end mark picks the recommended option.

What `decide` sends counts as the word of the person. That holds when the Principal runs it. It [marks the text of some other commands](note.md#text-the-principal-sends-on-its-own) that the Principal sends on its own.

An answer can wait while workshop is busy. A run can ask something new in that time. `decide` then sends the run nothing. It says the decision is gone. A merge sends the commit in the list instead.

Some choices wait for your own key. Once you have tried `decide`, the entry names that key in `your_key`:

- A draft of a PR or of replies waits for `prefix+shift+u`.
- A merge that [`without_me`](without_me.md) or a [key file](key_files.md) keeps from the Principal waits for `M` on the board.
- A PR leaves the list as soon as your merge of it passes.
- PRs that a run listed wait for `a` on the board, under the same rule.

## An answer lands on one stop

A command can wait while workshop is busy. It checks the stop again once it has the lock. If the run has moved, it sends nothing and says so. It logs no `decided` event either.

A run has moved once it stops again, even with the same words. A new step or reason counts too. So does a new turn of a talk, or going back to work.

- From the board, a command checks against the stop of the card. The board passes it in `WORKSHOP_STOP`. A talk takes no lock, so only the board checks it.
- In a terminal, `approve`, `send-to`, `answer`, `retry`, `override` and `merge-listed` check. Each notes the stop as it starts. A move before that goes unseen.
- In a terminal, `drop`, `rethink`, `resume`, `published` and `apply-edit` skip this check.
- `override` and `send-to` also work on a run with no stop. A run that stops as they wait refuses them.
- `decide` refuses a run that has moved. From the board, it also refuses a number given to a new question.

## A gate in the Principal chat

A Claude session settles a gate after [your click in a question box](without_me.md#settling-a-gate-on-your-click). That takes in the Principal, apart from a gate it can [settle with proof](release_steps.md#the-principal-settles-a-gate). In the Principal chat, [a go you type](typed_go.md) works too. There `decide` refuses a gate with no click or typed go. It also refuses another choice than your pick.

## A question from the Principal

`workshop ask <file>` adds one. The file holds the lines of a [decision card](../prompts/decision.md), plus `Holds up:`. Only `<repo>/<key>` on that line holds a run.

`workshop ask` warns you if the line has no `<repo>/<key>`. It also warns of any `<repo>/<key>` that matches no run. It adds the question either way.

The count of work items a question holds up starts from those runs. While the question is open, the tick makes no [look, retry or resume](hold.md#an-open-question-holds-too) there. `workshop ask drop <number>` takes one back. On the board, the question is [a row on Now](../../../../docs/reference/board.md#questions-from-the-principal).

## The record

`workshop ask <file>` logs an `asked` event, with each run or PR on the `Holds up:` line.

An answer by command or by a key on the board logs a `decided` event: see `workshop events`. Its `place` is the spot of the decision on the list, from 1. On a question from the Principal, `option` is the number of the option you picked. An answer in your own words has no `option`. An answer in a work item comment or in the pane of an agent clears the entry and logs nothing.

`workshop follow-ups file` and `skip` log a `decided` event too. Its `decision` is the number of the follow-up work item. It has no `place`.
