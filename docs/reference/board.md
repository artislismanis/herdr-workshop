---
type: Reference
title: "Board"
description: "`prefix+shift+b` opens a `workshop` workspace at the top of the list, with the board, the Principal and a shell."
tags: ["board", "keys"]
status: draft
---
## Board

`prefix+shift+b` runs `workshop open-board`. It opens a `workshop` workspace at the top of the list, or goes back to it. The workspace has three tabs, in this order:

1. `Dashboard`, the board. A new workspace opens on it.
2. `Principal`, the [Principal chat](operator.md#talk-to-the-principal). It starts as with `workshop lead`.
3. `CLI`, a plain shell. Workshop types nothing in it.

`open-board` makes any of the three that is missing. It leaves your tab in front. A board that had stopped is the exception: it starts again, in front.

`open-board` and `workshop lead` move the three ahead of all other tabs. So does anything else that opens the board. Those other ways start no Principal. Where herdr refuses a move, the tabs stay put.

Quitting the board closes its tab. The workspace stays while it has other tabs.

Opening the board costs no tokens or API calls. It reads run files, the event log and the backlog snapshot. The Principal costs none until it gets a prompt. Where a [handover file](operator.md#talk-to-the-principal) waits, it gets one as it starts.

An idle Principal chat still counts as running. That puts [its decisions](../../plugins/workshop/workshop/features/asks.md#who-settles-each-one) under With the Principal.

A run under With the Principal can stop for an answer or a gate. It can also stop after a [fresh read](../../plugins/workshop/workshop/features/fresh_read.md#the-stop). Each stop sends you one desktop notice, unless the Principal is [at work](../../plugins/workshop/workshop/features/principal_wait.md#who-is-told-of-a-wait). No reminder follows while the run stays under With the Principal.

Where the Principal can't start, the board and `CLI` still open. A notice gives the reason.

The bottom line of the board says when the installed workshop is behind `main`, from a look the `workshop sample` timer takes once a day, with the schedule on or off. Then `u` runs [`workshop update`](commands.md#commands), and the footer offers it only then. A refusal or a going back shows its reason until you press a key. `q` waits while an update runs. After an update the line says to quit and reopen the board, as the open one runs the old code. After a notification that something needs you, it opens on Now with that item picked. After a notice for a run under With the Principal, it opens on Now with nothing picked. A click on the notification does nothing, so its text names the key.

In the footer, the `s` key reads `s as a list` and the `L` key reads `L chat`. On a row, each key in the footer has one use. Its words say which.

The board opens on Now: everything that needs you, across all tabs, in the order to clear it and with how long each has waited. Then comes what merges by itself, what is held, what's with agents and what's up next.

### Rows

Every tab but Backlog, Shipped and Usage draws a row the same way: the symbol of the tab it belongs to (`▸` Delivery, `⌕` Review, `⟳` Operate), plain if it's yours and grey if it's someone else's, then its word, the name, the title, who it's with, its age and a CI dot: green passing, red failing, amber running, grey no CI. On something waiting on you the age turns amber after an hour and red after a working day, counted in your hours (see `[throttle]` under Limits), so a weekend off doesn't count. A day there is the average length of the days you list. A PR's age there is how long it's been yours to move, not when it last changed. Narrower than 100 columns, the who column goes so the title keeps its room. The row of a run with a PR has the work item and the PR number, such as `app/1099 #1112`. A listed PR with no work item reads `app#1112`. Where a name is too long, the repo name is cut first. A key that still doesn't fit is cut at its end. On a list 56 columns or wider, the PR number stays after it. `/` filters the list as you type, enter keeps it and esc clears it. So the work item or the PR number finds the row. A row under Needs you starts with [the number of its decision](../../plugins/workshop/workshop/features/asks.md), the same one `workshop needs-you` and the Principal chat use. In that chat, `approve 42` answers decision 42. A bare number there is a decision, `#12` is a work item or a PR, and the number of an option counts on its own card alone. [What each number means](../../plugins/workshop/workshop/features/typed_go.md#what-each-number-means) has the rest. After the number comes the saved title of the work item. A listed PR does not replace it. A snoozed row keeps it. Where there is none, the row gives the title of its PR or run. A row with neither says what is asked. A question from the Principal is one such row. What a row asks you is first on the card and in the side panel. A red base says which checks failed. A draft for your review never says what is asked. Each row is one line. Text that does not fit ends in `…`. At 57 columns or more, a saved title keeps some words. Workshop cuts a long name for that. It cuts what holds the merge and the folded helpers for that too. But it keeps a key and PR number of up to 21 columns whole there. All titles on that list then get less room. On a list too narrow for a row, its title is dropped first. The age is next, then the name and what comes before it. The CI dot always stays. Where a reply or a fix is folded in, the number is for the run the keys answer. Where that run has no question, the row has the number of the decision that waits on the PR. A card starts with the same number, as in `Decision 42 app/1099`. A tab's count is what waits on you there, and it turns yellow when something new has arrived since you last opened it. The bottom line says when the backlogs and the PR lists were each last updated. It also says which couldn't be.

On your open PR, the title starts with what holds its merge, such as `(checks red)`. That covers red or pending checks and open threads. `(after 4)` means it sits on the PR for `4`, and `(merge order)` means it merges after another step. A draft with no approval says so, unless the repo sets `merge = "admin"`. The board saves nothing about a clash, so no row has one.

In a board message, a `workshop` command in backticks gets its own row. So does one with a link or a `repo/key`. Commands and URLs stay whole. A long one runs past the edge of the board, or wraps at the edge of the screen.

### Reading the files

The board reads its files again when one of them changes. Your keys and clicks work while it reads. They act on what you see until the read ends. Then it shows the new runs, log and numbered decisions together.

- It parses the run files and log lines that changed.
- A snooze waits for the read to end. So does the next question after an answer.
- A read that fails leaves the board open with what it last showed. One line under the keys gives the error.
- It tries the read again every 5 seconds until one works.
- The board [saves its errors](../../plugins/workshop/workshop/features/board_errors.md) in a file.

### Sidebar, notices and keys

You don't have to watch the board. Each run's state shows beside its workspace in herdr's sidebar, as `held` in colour while it waits on you, followed by what the run has spent, as in `working $8.10`. A run under With the Principal reads `principal`. Install adds the state to herdr's space rows, so if you've set `[ui.sidebar.spaces]` yourself, add `"$workshop"` to your own rows instead. Rules of your own on it need `starts_with` rather than `equals`, which stops matching once there's spend. A run under Needs you for 30 minutes sends one desktop notice, at any hour. That means a stop, a talk on your turn or a draft in your-review. An unsent review or unsent replies count too. The heading of the notice reads `<repo>/<key> <title>`. The title is the saved one of the work item. A reply or fix takes the title of the work item it is folded under. It uses its own title where the work item has none. With no saved title the heading reads `<repo>/<key> is waiting on you`. Workshop cuts the heading at 80 columns. The body says what waits on you. Workshop hides tokens in it. The notice can come 5 minutes late, as the `workshop sample` timer sends it. A snoozed or settled run sends none. A new stop or turn sends a new one, as does a run that finishes again. A notice sent in working hours stands for that day's reminder. A PR with no run, or a red merge, gets no such notice. After a notice sent out of hours, the reminder comes at the next working look. Anything with no notice gets one notification after a working hour. All of it then gets one each working morning while it still waits, all in one. It comes from `workshop sample`, every 5 minutes, which reads local files only and makes no API calls. Once your pile spans more than one repo, Now starts with a chip per repo and its count. Clicking one filters the list to that repo, and clicking it again undoes it. Tab and Shift+Tab switch views. Tabs, rows and the buttons along the bottom work with the mouse as well as the keys, and the wheel scrolls. Clicking a row opens it. A click acts on what you saw as you pressed, even if the list moves. If what you pressed has gone, the click does nothing. Dragging selects text inside the list or the panel and copies it on release, with `wl-copy`. Shift+drag is your terminal's own selection, across the whole window.

### Groups and tabs

Every tab but Backlog, Shipped and Usage groups rows the same way, with a count in each heading: Needs you, With the Principal, Merging by itself, On hold, With agents, Waiting for data, With people and Snoozed. A heading with no rows doesn't show. Needs you holds only [what you settle](../../plugins/workshop/workshop/features/asks.md#who-settles-each-one). One list decides what needs you, and the tabs, their counts, the reminders and herdr's sidebar all read it, so they agree. Each run has one home tab: Backlog while you prepare a work item, Delivery until its PR leaves draft, Review from then on, and Operate once workshop has seen its merge. A run on a PR with no delivery, such as a review of someone else's PR or a reply on your own, lives on Review. A reply, CI fix, conflict fix or second AI review on a work item's PR folds into that work item's row, which takes the word of whichever is closest to done and names the helper in brackets, as `[reply]`. Its detail opens on the helper that waits on you. Where [more than one decision waits](#a-row-for-each-decision), each has a row. Finished work is a count, `Done lately N`, until `s` lists it, and `/` still finds its rows. `s` on Now lists what's snoozed in the same way. On Now and Operate, Waiting for data is a count too, until `s` or `/` opens it.

#### A row for each decision

A row holds one decision at most. A work item can have two, such as a draft and a stopped conflict fix. Each then gets a row, in the group of the one who settles it.

The row of the fix has `[conflict]` before its title. The number, the card and the keys of a row are for its decision alone. That goes for `z` too.

The board, the page, `workshop status` and `workshop needs-you` then count alike. Only the board leaves out a snoozed row.

Your dropped go on the PR gets a row beside a stopped fix. Its keys act on the PR and never on the fix. A decision nobody can act on yet gets no extra row. One is a dropped go on a ready PR while a fix runs.

#### What waits, but not for you

Rows under With the Principal, Merging by itself and On hold give a reason after the title, where there is room. The detail of the selected row has it whole. They don't count on a tab and send no reminder. `workshop needs-you` still lists each of their runs that has stopped or finished.

- **With the Principal** holds what the [Principal](../../plugins/workshop/workshop/features/asks.md#who-settles-each-one) settles. Now lists it, with a count in the heading. You can still open a row and answer it. The first answer holds. With no Principal chat, these rows are under Needs you. The heading of Needs you then says `no Principal chat runs`.
- **Merging by itself** holds a finished work item that [the tick merges](../../plugins/workshop/workshop/features/merge_by_tick.md), and any PR you gave a go. The row says what the merge waits for, such as `after 1132`. After your go on a draft that needs no update, it says for 90 seconds that the PR left draft and waits for checks to start. After that, it says the checks haven't finished. Where your merge fails, the row moves to Needs you with the reason. The row also moves there where [the merge is yours to make](../../plugins/workshop/workshop/features/merge_by_tick.md#where-the-board-lists-it).
- **On hold** holds a run you put on [hold](../../plugins/workshop/workshop/features/hold.md), with the reason.
- **Waiting for data** holds a merged run between two looks at its [checks after the merge](../how-to/deploy.md#deploy). No agent is on it. The title starts with the time to the next look. Then come the count so far and what the run waits for. It reads like `(look in 5h0m, 3 of 10 PRs, for 10 merged PRs)`. A narrow list cuts off the end. A long count or wait is cut at any width. The title says `the look is due` once that time has passed. In preprod, past its third try, it says `waits for prod`. `n` looks at once, and `d` drops the checks. A failed check moves the run to Needs you as a `Follow-up after release`. A run with [`Measure:` steps](../../plugins/workshop/workshop/features/release_steps.md#steps-that-wait-for-data) waits here too. Once the data is in, the title says `waits for the figure`.

A PR isn't yours while it waits for its turn to merge, its checks or a conflict fix. It is under Merging by itself, On hold or With agents. Where no tick has ended for 15 minutes, a merge the tick was to make goes to you or the Principal.

A row that no rule gives an owner is under Needs you. It says why, where there is room after the title. The detail has the whole reason at any width. An open board sees a Principal chat start or end within a minute.

#### Questions from the Principal

An open [question from the Principal](../../plugins/workshop/workshop/features/asks.md#a-question-from-the-principal) is a row on Now alone. It says `ask` and `Principal`, then the question. `a` opens its card, and `enter` on the row shows it in full. It gets no notice after half an hour, as that is for runs. Its reminder comes after a working hour, then each working morning. `z` puts it aside. It belongs to no repo, so it stays in view when a chip narrows the list. If someone has dropped the question, your answer changes nothing and the board says so.

The question [whether to queue a work item](../../plugins/workshop/workshop/features/gate_pick.md#a-work-item-that-is-being-planned) is such a row too. It has the work item in place of `Principal`. A [suggestion from a comment](../../plugins/workshop/workshop/features/other_comments.md) is such a row too, and `a` gives you `Add it` and `Leave it`.

### Settled and snoozed runs

A run settles, and leaves the live lists, when its PR has merged and workshop never handled that merge, as with a reply, or a delivery with no `merged_by`. It also settles when it is done, has no open PR, and has had no new event for `done_hours`. What waits on a person never settles by time: a draft at your review, a run at `preprod`, a run waiting on data with people, an open PR with reviewers, and any ask after workshop handled the merge, such as the release gate, the after-merge step and the live check. The merge does not settle a card for what a second AI review found on that PR. A settled run stays in Done lately on its home tab for `done_hours` from the time it settled, and for 72 hours on Operate. Workshop keeps each settle in `settled.json` in the state folder, so it holds once the merged PR leaves the snapshot. A new stop ends a settle. A run that stops or waits after settling is back under Needs you. There are two exceptions. A run stays settled once its work has ended, as when its PR merges. So does a run whose PR merged without workshop, while the snapshot lists it. Stops are logged to the whole second. One already logged in the second a run settles doesn't end that settle. The board and `workshop sample` read local files only to work this out, and make no API calls. `workshop needs-you` leaves out a settled run, and so does the count for `max_waiting`.

`z` on a row under Needs you puts it aside, for an hour, until the start of your next working day (from the hours in `[throttle]`), or until it changes: a new status, step or reason for a run, and a new state or head for a PR with no run. A snoozed ask leaves Needs you, the tab counts and the reminders, and its run reads `snoozed` in the sidebar, which no colour rule matches. `max_waiting` still counts it, and `workshop needs-you` still lists it. `z` on a snoozed row wakes it. In the sidebar, a run that merges by itself reads `merging`. One on hold reads `held`. Snoozes are in `snoozed.json` in the state folder, so they last past a restart and reach a board open in another pane. The sidebar words `held` and `drafted` keep their spelling.

### The run timeline

Opening a run shows its steps as a timeline under stage headings, where green is fine, amber waits on a person or had to go round again, and red has stopped, with rounds, verdicts, cost, the log and what to run next. Under the running step is the proof it's alive. A command such as `qa` shows its last three lines of output and how long ago they came. CI lists each check with its state, how long it has held that state, and its link. An agent shows when it last did something, and Copilot when it was asked. A step quiet for 10 minutes, or a check stuck for 20, shows in yellow.

### Operate, Backlog and Review

Operate holds what comes after the merge: work items waiting to reach `preprod` or `in prod`, release steps that need you, and sweeps, with when each last ran and runs next. What they turn up becomes new work items on the Backlog. The Shipped tab after Operate lists delivered work by week: see [its page](../../plugins/workshop/workshop/features/shipped.md). Backlog is [one list](#the-list-on-backlog). Review lists PRs in review, yours and others', in the groups under [Groups and tabs](#groups-and-tabs). Waiting on you, someone's PR says `review`, and yours says `respond` to comments, `fix` for failing CI, or `merge` once approved, or where [nobody has to review it](work-items.md#prs). Waiting on people, who says the reviewers or the author. While a run is live, its word shows instead. A yellow title means someone else reviewed it before you. Needs you is in the order to clear it, closest to done first, on every tab: `held`, `fix`, `ask`, `check`, `merge`, `respond`, `review`, oldest first within each. When the row you've selected stops needing you, the top one is selected. The detail gives the same word with the reason beside it, and the stages are under Workflow. Reviews and replies live here. Drafts aren't in review, so a delivered one stays on Delivery until your review lets it go, then moves to Review and leaves Delivery, and a draft you opened yourself shows under Needs you as `draft`. Enter shows the next move, the agent's briefing, the workflow, then reviews, threads and comments from the last refresh, with open threads first and `blocking:` comments in red. `g` goes to a run's workspace, with hunk open on a draft PR, and `o` passes on the PR's link, and `r` refreshes the backlog and PRs, which makes API calls but uses no tokens. Anything you do, from the board or a finish popup, does the same once and quietly, and if GitHub's hourly limit runs out it waits 10 minutes. On a window 130 wide or more, Now, Delivery, Review and Operate show the selected item's detail in a panel beside the list. It opens with [what the item asks of you](../../plugins/workshop/workshop/features/question_first.md), with keys for that under it. The other actions are on the bottom row. Clicking a row selects it, the wheel over the panel scrolls it, and so do Page Up and Page Down. Enter still opens the detail full width, where up, down and the wheel scroll it, as in the panel. A click opens a report there. `w` draws the whole board 56 columns wide for a phone: Collie and other phone clients mirror the pane at your desktop's size, so the board can't tell. Only the current tab keeps its name in the header, and the keys and the status line wrap onto more rows. `w` again goes back.

#### The list on Backlog

The Backlog is one list the width of the window. Its sections are `Next, in order`, `Designed`, `Planned` and `New`. The first is the queue, in the order work starts.

Work items free to start come first, then those that wait on a blocker. Within each group, those [labelled `priority`](work-items.md#putting-a-work-item-first) lead. Then those that [unblock more](work-items.md#start-work-in-the-order-of-its-links) go earlier. Ties go repo by repo, each in the order of its queue.

A row in the queue has its place there, such as `1st`, which a filter doesn't change. Where a decision on the work item waits for you, its row starts with [the number of that decision](../../plugins/workshop/workshop/features/typed_go.md#what-each-number-means). No other number on this list is a decision.

Each row ends with the size and risk from the labels of the work item. With no size label, or two, the size is blank. Risk works the same way. On a narrow window the board cuts the title and keeps the size and risk. A `repo/key` over 24 characters is cut at any width, the repo name first.

A queued work item that waits on a blocker [names it](../../plugins/workshop/workshop/features/queue_order.md#the-text-of-a-wait) after its title. A skipped work item says why there. A work item in a talk has the state of the talk there. Open a skipped work item to read a long reason in full.

- Up and down go through every row.
- Left and right go to the first row of the section before or after.
- Enter or a click opens the work item, or its talk.
- `p` offers the selected work item first, or takes another work item or an idea.
- `Q` queues the selected `designed` work item at once, with any work items split off from it.

### A run's detail

A run's detail is built around what to do next. A stopped run starts with [its question](../../plugins/workshop/workshop/features/question_first.md). The rest is folded under a line, and `f` opens it. In it, Needs you comes from the `## Needs you` section of the report that stopped it. Any text that was cut above comes before it, in full. The Workflow section comes next, as a tree under stage headings that carry the stage's colour, status and total, each with its verdict, rounds, how long it took by the clock and latest report. A step's time runs from the step before it ending to its own end, over every round, so waits on CI, the usage limits and you count: a gate says `waited 3h`. Stage headings add the cost, and `workshop explain` has each step's tokens, agent minutes and cost. The stopped step shows its findings in place. Before each verdict, `◆` means workshop checked it, from a command's exit code or the PR's CI, and `◇` means it's an agent's opinion, so read its report before trusting it. A gate's verdict is yours and has no mark. A round that a later step sent back gets its own row under the step, such as `round 2 ← ai-review CHANGES_NEEDED`. `▸` marks the report to read first. Older rounds sit behind `+2 older`, or press `e`: `ai-review.md` is always the latest, and `ai-review-1.md` is the first round, counting up. Enter or a click opens a report, and `esc` goes back.

### Colours and cards

Colours are the terminal's own, so the board follows its colour scheme. Use herdr's `terminal` theme to match. Press `a` on anything stopped for you, and a card opens at the bottom with [the short text](../../plugins/workshop/workshop/features/question_first.md#the-short-text): the ask, why it matters, the background, the recommendation and the options. Each option row starts with the agent's own words, which are what a pick sends. With more than one card, the agent's ask goes before them. The ask, the reasons and the recommendation are from the card of the Operator. With no such card, they are from the card of the agent. Where its ask differs, a `Your answer goes to:` line under the options holds the agent's ask in full. An option that isn't picked is cut after a few rows. A cut ask or option ends in `…`. So does a cut line of background. A card too tall for the window drops rows until it fits. The lines between the ask and the options go first. Then go the links. Then go the ends of other options and of the picked one. The end of a picked option with [a long standing decision](../../plugins/workshop/workshop/features/question_first.md#the-short-text) goes later, right before the end of the ask. Then go the other options. Then go the key hint, your other typed rows and the end of the ask. The `Your answer goes to:` line goes after those, from its end. A `You typed:` line goes next. The start of the ask and of the picked option stay. So does the start of each line on the keep offer. [The whole sum-up of a suggestion](../../plugins/workshop/workshop/features/other_comments.md#useful-sum-ups-wait-on-your-list) stays too. A card with no room for it takes no yes. The recommended option is first and picked, then the stop's own options, and room to write your own answer. [Some cards open with no row picked](#cards-with-no-row-picked). Up and down choose, typing writes your own, and enter confirms. The run's next question follows by itself, and when it's done the board moves to what needs you next. `d` drops the run. A stop workshop makes itself shows the same card: [why it stopped](../../plugins/workshop/workshop/features/question_first.md#the-short-text), any advice from the Operator and its own options. No row is marked `(recommended)`, as nobody checked the rows. An `Approve and merge` row follows the first. A stop with one way on, to run it again, also offers to send it back, which opens a card of the earlier steps and sends `send-to <step>`. A stop for changed hooks or a committed secret offers no send back. That would accept them. A [stop a guard made](../../plugins/workshop/workshop/features/question_first.md#a-stop-a-guard-made) has no recommended row and no advice from the Operator. Drop it comes last and opens the card `d` opens. Arrow keys, home, end, `ctrl+w` and `ctrl+u` edit what you write, a paste goes in whole, and `esc` keeps a draft. Each answer runs the matching `workshop` command and leaves a comment on the work item. An agent's question answered anywhere but on the work item gets a `No longer needed:` comment under it. Passing a failed step is rare enough to stay a command, `workshop override`.

The card comes from `ask.md`, or from `## Decision` in the report of a gate.

Its ask has at most 15 words. It has one to three `Why now` lines of 15 words each. It has one to three options of 20 words each. The recommendation has at most 15 words and names an option. The card of a review can have a `Fixes:` line with the numbers of the options that [ask for a fix](../how-to/send-work-back.md#answering-a-stopped-review). Workshop ignores a `Fixes:` line it can't read. On the card of a rework, [a pick of the recommended option is a yes](../../plugins/workshop/workshop/features/own_rework.md#your-pick-on-the-card). The card must list that option on its `Fixes:` line.

The card of a plan can have a `Built on:` line with the number of one option. [A pick of that option starts the build](../../plugins/workshop/workshop/features/gate_pick.md), and any other sends the plan back. Each option row then says what its pick does, such as `(starts the build)`. In a set of cards, `Agree` picks the option the plan is built on.

The agent gets a missing or broken card back once, with the limits it broke. If the second card breaks a limit too, you get the report with a note.

At a gate, workshop adds [the background](../../plugins/workshop/workshop/features/question_guard.md#the-background-of-a-gate) after the reasons. Those lines say what the change does. At a `release` gate they also list each step to do by hand. What a pick causes is on the row of its option. A short window drops the background first. The detail of the run holds it all.

#### Cards with no row picked

These cards open with no row picked, so no row is bold or has a `›`:

- The card that drops a run, from `d` or from `Drop it`.
- A card of two or more rows with none recommended. The talk row doesn't count.

There `enter` sends nothing, and the board says `Pick a row first, or type an answer.` The down arrow goes to the first row. A number picks its row on a card that numbers its rows. In a walk, `s` and `z` still work. A kept draft and `t` still open a card on a picked row.

On any card, `enter` on your own empty row says `Type an answer first, or pick a row.`

### Your review

Each run works in a linked worktree, grouped under its repo's workspace in herdr, which opens if it isn't already. A finished run opens hunk beside its agent, with the reviewer's notes on the diff. In a delivery those are its `note` findings and anything else it wants you to look at. They carry over from round to round until the code settles them, and a rework starts them afresh. A note that can't sit on a changed line waits on the first change as `PR-level:`, and goes in the PR-level comment if you post the review. The detail shows the reviewer's handover: what changed, and a recommendation to approve, or to approve after named checks. The work item's Draft PR comment carries the same text. Comment in hunk and send those with `prefix+shift+s` to the run's own agent, the one that planned the tasks. It talks them through with you, pushes back and edits nothing. A plan you agree goes to `rework.md`, and workshop runs `build`, the checks and the AI review again, then brings the draft back. A PR already open for review goes back to a draft first, so reviewers wait for the new round. hunk sends to that agent even after a step pane closes. While a run waits on you, its agent panes read `answer on the board: a on Now`, as workshop never reads what's typed there.

`prefix+shift+u` finishes a review, and offers only what applies. On a draft from delivery, `r` pushes the agent's fixes and marks the PR ready in one go, and you're back on the board. Once it's ready, `p` pushes later fixes. With nothing to push, `c` posts the notes as a PR comment. GitHub won't let you approve your own PR, so ready is the end of it. One key picks, the result shows for a second, and the popup only stays if something failed. Anywhere else it's a plain PR review, with approve and request changes. Nothing is pushed until you choose it there.

`M` on the board also takes a draft, once its run has finished. It takes the PR out of draft first. Then it merges, unless something [holds the merge](../how-to/deploy.md#deploy), such as a missing approval. It merges only what is on GitHub, so fixes you haven't pushed are left out.

A stop's card numbers its rows. A number picks a row and `enter` sends it. With no draft, `enter` alone takes the row marked `(recommended)`. An agent's rows keep the numbers the agent gave them, as its report cites those. The recommended row stays first, so the numbers can be out of order. Once you're writing your own answer, a digit types. To start an answer with a digit, move down to the row for your own answer first. `tab` moves to the next stopped run's card, in the order of Needs you, and `shift+tab` goes back. Your draft and your place in a set of cards are kept. Both come back only at the stop where you left them. A new question drops the answers given to the old one.

`D` opens your open questions one after the other. See [the walk through your questions](../../plugins/workshop/workshop/features/walk.md).

A card stays until you close it or answer it. While a card is open, the next question of a run you answered waits. So does the offer to keep an answer. A recommended row ends in `(recommended)`. Workshop never sends that mark, or the one that says what a pick does.

`enter` sends your answer only while the run is still at that stop. Your answer waits its turn while another command runs. The board checks the stop again before it sends. That command then [checks under the lock](../../plugins/workshop/workshop/features/asks.md#an-answer-lands-on-one-stop) too, apart from a talk. If the run has moved on, the agent gets nothing and the board says so. The drop card from `d` follows the same rule on your turn. A new turn there counts as moved on. The message holds the words you typed, so you can copy them. If the run has stopped again, the board opens the card for that stop. That card waits while another card is open. Nothing is typed in it. A `You typed:` line shows your old words until the card closes. This can reopen a card you've closed.

That message and a failure message stay until you press a key. Resizing the window leaves them up. Until you press a key, any later message is added to it. So you don't lose one you haven't read. The text of [each note your answer closed](../../plugins/workshop/workshop/features/note.md#a-pass-by-hand-can-close-a-note) stays in the same way.

Some cards ignore `enter` for one second, so a double press can't answer them unread. Each ignored `enter` restarts the wait. Holding `enter` down can't answer them either. Other keys work at once. These cards open by themselves and wait:

- The card for a new stop
- The next question of a run, once your answers are sent
- The keep offer
- The size card
- The second merge ask
- Each card after the first in [a walk](../../plugins/workshop/workshop/features/walk.md), apart from the card that `z` opens

The drop card that `Drop it` opens waits too. Any other card takes `enter` at once. That includes the drop card from `d`.

A stop's card also has links, each only where it has something to open. Each takes a click or a key, and the card stays.

- `^R opens the report`, on `ctrl+r`. The report of the step shows on the board. `page up` and `page down` scroll it.
- `^D opens the diff`, on `ctrl+d`. The diff shows in hunk in the workspace, with or without a PR. It never counts as your review.
- `^G opens the run`, on `ctrl+g`. It shows the detail of the run.

The buttons in the panel beside the list do nothing while a card is open.

Where workshop writes the card for a stop, its own options give their gain and cost. The card says nothing was checked. Other cards, such as for size, risk, merge or snooze, take digits as text and ignore `tab`.

The card for a [diff to a protected file](../../plugins/workshop/workshop/features/protected_edit.md) has the files, the reasons and how many lines change. Pick its first row and press `enter` to open a terminal beside the board, which prints the diff and asks for your yes. No key on the card applies the diff. Your own words go to the agent as a note.

### What the board logs

The board logs what you do on it, and how fast it is. Both go to the event log on this machine. Where you set up [telemetry](../../plugins/workshop/workshop/features/otel.md), their fields also go to the telemetry store. The board writes `board_ask` events for a run's question (shown, peeked at, snoozed, answered) and `board_session` events for a session (opened, first action, each tab visited). They hold kinds, times, counts and choices, never the text of a card, an option or your words. Each is written once, as it happens. On a wide window, a click that picks the row of a question [counts as a peek](../../plugins/workshop/workshop/features/question_first.md#clicks-that-count). An answer that waits for another command is written when it's sent. A board closed by killing its pane keeps what it wrote. `workshop stats` adds them up, and `workshop events` lists the fields.

The board logs its speed as [`board_timing`](../../plugins/workshop/workshop/features/board_timing.md) events. About once an hour, each tab with times gets one.
