---
type: Reference
title: "The Operator"
description: "The Operator, what it keeps and proposes, reconcile on merge, follow-up work items, and talking to it."
tags: ["operator", "principal", "lead", "decisions", "reconcile"]
status: draft
---
## The Operator

A run that stops with its own question gets a look from the Operator first, on the next `tick`. It reads the question, the work item, the repo's `AGENTS.md` and `CLAUDE.md`, and the `## Standing decisions` section of your `workflow.md`. Where a decision settles it, the Operator answers the run, and the work item gets the answer with the line it came from. An answer that names no line in those files stays a suggestion.

Otherwise the question stays with you. The card and the detail on the board show what the Operator suggests. The same look also returns a sharper card for the question, in the same `Ask`, `Why now`, `Option N` and `Recommendation` lines. The Operator is told to keep the card to one issue and to say what it checked. It also writes a gain and cost per option, which the board doesn't show. The board takes the ask, the `Why now` lines and the reason from it. The option rows hold the agent's own words, which are what a pick sends. With more than one card, the agent's ask goes before them. Where the two asks differ, the card also holds the agent's ask, as that's the question your answer goes to. A card that breaks a limit, or changes the count of cards, the option numbers or the recommended number, is dropped and the agent's card shows. The card is kept in `operator.json` beside the question, so an answer, the standing decision and the one look per question all key on the agent's text. A question from a step with a [denied call](../../plugins/workshop/workshop/features/denied.md) gets no look, as a yes can't lift a denial. Run what you agree to yourself and answer that it's done. Or tell the agent to go on without the command. The Operator is told never to help an agent get round a denial. That holds for questions and for stopped steps. Your answer goes to the agent in the message itself, with who gave it, as auto mode trusts a message and not a file. An agent never approves or merges a PR. It lists the PRs in `merges.md` and asks, and the card offers to approve and merge them. The head commit of each is recorded when workshop asks, and the card shows it. That runs `workshop merge-listed <[repo/]key>`, which approves each one and merges it as `M` does, only at that commit, then tells the agent what merged. A listed PR behind its base is brought up to date as for `M`, and the agent is told only once none is waiting for checks. Pressing the card again meanwhile changes nothing. Where a PR has moved since, or no commit was recorded, it isn't merged, and workshop asks you again about that one, once, at its head now. If it moves again, the agent is told instead. After you answer, a card asks whether to keep the answer as a standing decision. Most answers are for one run, so only a yes adds it to the repo's standing decisions, as the question and your words. The card that asks shows both. It cuts a long answer, and the line kept holds it in full. `workshop keep <[repo/]key> <text>` does the same. The line goes into the first of these files that exists. One is `~/.config/workshop/repos/<repo>/workflow.md`. Next comes `.workshop/workflow.md` in the repo. Last is the shared `~/.config/workshop/workflow.md`. With none of them, `keep` makes the first one. `WORKSHOP_REPOS` moves that first file. A write that fails saves nothing and says so. Tidy the line by hand if it reads badly.

### Clashes between two plans

The Operator also weighs [two plans that set opposite rules](../../plugins/workshop/workshop/features/plan_clash.md), before the waiting run builds. It picks a rule at low or medium risk, and you get the rest. Here it can pick from its own judgement. It answers every other question from the standing decisions and the repo's guidance alone. These looks are paid from `daily_usd`.

### What it keeps, and what it proposes

Each answer you give at a stop is kept once, with the question, the repo, the work item, the date, what you did (`answer`, `approve`, `reject`, `override`, `retry` or a work item `comment`) and your words, or the act where you gave none. It's `answers.jsonl` in workshop's state folder (`~/.local/state/workshop`) on this machine, and `workshop answers` shows it. Workshop never syncs or shares it, so nothing in it crosses machines, and it's never read as instructions. It holds what you typed as you typed it, secrets too. What the Operator or a rule does isn't kept, nor are answers given in an agent's pane, `merge-listed`, or your say on a proposal. Workshop also keeps what [the Principal says at a stop](../../plugins/workshop/workshop/features/note.md#text-the-principal-sends-on-its-own), with `by` as `principal`. Your own entries have `by` as `person`, and older entries have no `by`. The Operator gets all but those with `by` as `principal`. It isn't told you gave an answer whose [`source`](../../plugins/workshop/workshop/features/audit.md#who-gave-the-answer) is `session`.

When you've answered something new, the next `tick` gives the latest 50 answers to the Operator, which proposes a one-line standing decision where alike answers recur, or one answer plainly holds beyond its work item. You're notified, and `workshop status` counts what's waiting. `workshop decisions` shows each with the answers behind it and the file it goes into. `workshop decisions go <number>` writes it under `## Standing decisions`, and `no <number>` stops it being proposed again, from any repo. Nothing is written without your `go`, and a line that looks like a secret is never written. A line with a character that no screen draws is never proposed or written. A proposal isn't asked where it cites no kept answer, or one work item's answer with no reason it reaches further, or an answer behind an earlier proposal, or where the file already has the line.

Answers on more than one repo go into `~/.config/workshop/workflow.md`, which every repo reads, and the card says so. `go` creates it where it is missing. Answers on one repo go into the `workflow.md` that repo reads, or else the shared one. The Operator, and the check for a line already held, read the shared file and the repo's own.

Some stops need no judgement, so a rule takes them before the run stops. Nothing is sent to you or the work item: the run goes on, its log on the board shows `rule_retried`, the events log says which rule, and `workshop stats` counts them. Each rule works once for each step of a run, and no retry, yours or the Operator's, gives it another go. Pane busy is the exception: each agent start gets its own tries. Of these rules, only pane busy applies to a [second check](../../plugins/workshop/workshop/features/second_check.md).

| Rule | The stop | What happens |
|---|---|---|
| pane busy | herdr refuses to start an agent, as its pane isn't a free shell yet | It's tried twice more, after 5 and then 10 seconds, before the run stops with herdr's words |
| prompt stalled | herdr typed a message to the agent of a step and saw no work start (`agent_prompt_stalled`). The message can be the prompt of a step or a talk. It can be your answer or a later message too | Workshop first asks herdr for the status of the agent. A working agent got the message late, so it gets no second one. If herdr calls the agent `unknown` or gives no answer, the run stops. Otherwise the same message goes once more, in the same tick. The run stops if that try fails too. The step then keeps your answer, notes and the findings it was sent back with. A retry by hand sends them. A failed call to wrap up at `soft_minutes` stops nothing. The next look sends it again. The prompt that opens your review after a run gets no second try |
| agent gone | herdr says it knows no such agent, mid-step, or you closed its pane. A lookup that fails some other way (a timeout, no server, an answer that can't be read) is asked again a few times, then left for the next tick with an `unanswered` event, and never counts as gone. Once herdr gives no answer at all in a tick, the tick's other lookups aren't tried, so it waits no longer than one lookup does (about 33 s if herdr hangs, 3 s if it isn't running), and the next tick asks again in full. The board's status line says herdr isn't answering until a tick where it isn't missed. One answer that can't be read doesn't stop the others being asked | The step starts again, at once. One that was waiting on a usage limit starts after the reset, [early or planned](safety.md#limits) |
| time limit | A `qa` that changed no files, or a `fresh` step's agent with no report yet. A fresh `build` counts even with its report begun. No agent counts after a denied call in that round. Other commands aren't taken, as one stopped partway may have left work half done | The step runs again, `qa` after a minute, so the stopped one's cleanup is over. The commits and edits of `build` stay in the worktree. Its new agent is told to keep them and start from any report begun |
| process died | The `qa` command, its preflight, the base or head run of the proof, or a hidden test run. Each ended with no exit code. None changed files or lost an edit | The step starts again after 10 minutes, once whatever killed it is likely over. The preflight runs ahead of `qa` |
| no report | An agent ended its turn with no report. Not taken after an API error that won't pass. Nor after a denied call in that round. Nor where the usage limit cut the step off a second time, or gave no reset time | The old agent is closed. A new one starts at once and is told which file is missing |
| Copilot | No review in time | It's asked again after 10 minutes |
| CI pending | CI hasn't finished in time | The checks are watched for 30 more minutes. Nothing is pushed or started again |
| GitHub | A `gh` call in `open-pr`, `ci` or `copilot` met a 502, 503, 504 or a dropped or timed-out connection. In `copilot`, only while waiting for the review | The same thing is tried after 5 minutes |
| API error | A passing API error cut off an agent step before it wrote its report. Passing means a dropped connection, overload, 5xx or timeout. The rule also takes any agent step cut off with its report begun. A verdict in that report changes nothing. In both cases any other API error stops the run at once. After either kind of error, a talk waits as your turn. A usage limit has its own wait | The step runs again after a minute. The new agent for `build` starts from any report begun |
| quiet | herdr says an agent is working, but its pane and branch have shown nothing new for `quiet_minutes`, 20 by default | Workshop presses Escape in its pane and tells the same agent to carry on |

The quiet rule catches a turn that froze, as after a dropped connection. herdr reads the agent's state off its screen, so the frozen spinner still reads as working. A working Claude counts the seconds on screen, so a pane that holds still has stopped. Each tick compares all the pane shows and the branch head with the last tick. Output or a new commit resets the clock. An agent that waits on its own background work and a pane that can't be read are left alone. It covers talks too. A second freeze in the step stops the run. Set `quiet_minutes` at the top of the config.

Some stops get no rule, as a second try is unsafe or would fail:

- A `qa` or preflight that changed files, or whose files can't be checked. The next `qa` would let those files into the PR.
- A run of the proof or a hidden test that changed files, or whose files can't be checked. A new proof would start from those files.
- A base run that lost an edit. Someone has to get the edit back first.
- A preflight that failed or ran out of time. It checks your login, which only you can renew.
- A test run for a review finding that ended with no exit code. Only the proof and `qa` commands are taken, so it would need a rule of its own.
- A report with no valid verdict. Its agent was already asked once for a verdict line.
- The run's own agent out of time, as in `tasks`. It may still be working, so a new prompt would queue behind that.

The restart after `time limit`, `process died` or `no report` can fail, as when herdr can't open a pane. The run then stops with the words of the first stop. That restart doesn't count as the one try of the rule, nor in `workshop stats`. Workshop also forgets the restart if the run stops, such as for changed hooks. It then never takes your next retry for that restart.

A process kill can end a tick while it starts an agent. Workshop saves the name and pane of the agent before each new start. The next tick can then find that agent. For a `fresh` step, it closes an idle one and starts another. An idle agent of the run can get the prompt instead. An agent at the folder-trust prompt is closed and replaced.

Where the next tick would replace an agent at work, it waits instead. It logs `unanswered` and leaves that agent open. An agent at a permission prompt counts as at work here. The `prompt_minutes` stop does not cover this wait. If `unanswered` keeps coming, look in the pane of that agent.

A [read-only step](#changes-left-by-a-read-only-step) differs once workshop sends its prompt.

Workshop talks to one herdr server, `~/.config/herdr/herdr.sock` unless the top-level `herdr_socket` names another: the path `herdr session list` prints for a named session. It is never taken from the `HERDR_SOCKET_PATH` of whoever runs the command, as herdr runs `workshop advance` for every server on the machine, and a throwaway one made live agents look gone. Every herdr call uses it, including doctor's `herdr server` check, which warns when your shell is in another server. Change it only with no run in progress: the new server doesn't know their agents, so they read as gone.

Two more bounds stop a run for you. An agent at a prompt in its pane stops the run after `prompt_minutes`, 10 by default. A [limit menu](safety.md#limits) is waited out first. herdr reads that off the screen too, so a pane that still moves starts the count again. A step still going at twice its time limit stops at that deadline. A wait for a usage limit doesn't count, and a rule's restart keeps the deadline. Time in line for a [full test suite](commands.md#this-machine) doesn't count either, for the time limit of the step or this deadline. herdr's `unknown` never counts as done, as only the report proves a step finished. Each stop says what herdr last said and for how long. None quotes the pane, as it can show a denied command. `stall_minutes`, 45 by default, sets a mark and no stop: a build agent that herdr says is working, with no new commit for that long, shows `stalled` on the board and logs one `stalled` event until it commits or reports. Read-only steps never commit, so they get no mark.

Four more stops clear themselves, with no rule count and an event in the log:

- A checkout removed under a run is made again from its branch, and logs `worktree_gone`. This covers a fix, reply or PR review run whose checkout its delivery also records, and a fix no longer takes a delivery's checkout that has gone. A branch that went with it stops the run, as its commits are lost.
- A read-only step that changed clean files gets them put back, and logs `discarded`. A commit, or a change to a file already changed, still stops. That stop is yours, and the Operator leaves it alone. [Changes left by a read-only step](#changes-left-by-a-read-only-step) says when workshop looks.
- A run held on a prompt in its agent's pane goes on once the agent has finished. The tick logs `went_on`. An answer that waited for the prompt goes to the agent then.
- A `gh` call that can't connect to GitHub is tried three times. Where the GitHub rule allows, the step then waits for the next tick, and logs `offline`. A connection dropped after the request left still goes to the GitHub rule. A tick that finds `api.github.com` or the Jira host doesn't resolve does nothing at all, and logs `unresolved` once per outage, with the nameservers. It logs it again, with no reason, once names resolve.

Gates and talks with you are never taken, bar a frozen talk under the quiet rule. Nor is an agent that's gone or out of time with a question for you. Nor is a [stop for spend](#a-stop-for-spend), even where the step failed. Changed hooks still stop the run before a new agent starts. A step sent back, such as after `ai-review` or red CI, starts again with those findings. A flaky check's rerun counts as a rule too: see Fixing CI on your PR.

A stop with the code `unknown` gets no rule and no look. It waits for you, or for your answer in the pane. [The list of codes](run-files.md#the-reason-code-of-a-stop) says what each one means.

Any other stop, or a second one that a rule has had its go at, stops the run and gets a look too: a test that hung, an agent that went away or a check that timed out. The Operator reads the stop and the end of the step's report. Where the cause looks passing, it runs the step once more, with a note if one helps, and the work item says why. It retries a step once for each reason it stops for. Reasons of one kind count as the same. Two agents that went away are one example. All reasons it can't sort are one kind. Once it has retried a step for a kind, it leaves the next such stop. That stop gets no look, and its card says why. The Principal chat takes it first. An older `operator.json` lists steps with no reason. Workshop reads the kind from the question in that file. That works for the last step listed, where the question names it. Any other listed step gets no retry. A look the 5h or weekly limit refuses isn't given up: it waits for the reset and is then made, rather than leaving the stop or question to you. A gate, a talk with you and a stop only you can clear, such as a rejection or someone else's push, never get a look. Nor does a stop where the agent left a question open. A question the agent writes during the look stops the retry too. Nor does a stop at a round cap. [The review cap](#the-review-cap) has the one case that does. Some runs get no look, retry or resume. These are runs [on hold or named by an open question](../../plugins/workshop/workshop/features/hold.md). A stop the Operator leaves shows its reading on the board. Looks at stops are paid from `stops_usd`, and looks at questions from `daily_usd`. The Usage tab adds up both, and the spend on [follow-up work items](#follow-up-work-items).

- It never answers a gate, but for one line of the `release` gate: a live check that passes closes its own line, and you still answer each other gate and line. It never answers anything that merges, posts, spends money, touches preprod or prod, or changes what a dealer sees. The Principal is another matter. At low or medium risk, it can [settle a gate after the merge](../../plugins/workshop/workshop/features/release_steps.md) with proof.
- One look per question, one for proposals when there are new answers, and no more of either once the day's spend reaches `daily_usd` under `[operator]`. `daily_usd` is 5 dollars unless you set it. Looks at stops have their own cap, `stops_usd`, 5 dollars by default. A look costs about a quarter of a dollar.
- The Usage tab shows what it did this week: how many questions it answered and left for you, its five latest with the line it used or what it suggests, and its spend today.
- `[operator] enabled = false` turns it off, proposals too. Answers are still kept.

### Changes left by a read-only step

Workshop looks at what a read-only step changed before some restarts. A rule, the Operator or a wait at the limit menu can cause one. So can a send-back by the second check or a lost checkout.

In a checkout workshop made, it puts clean files back. Any other change stops the run for you. An edit workshop can't put back stops it too. Where workshop can't read what changed, the run stops too. Four cases differ:

- Workshop cut the turn off itself. A changed hook then stops the run and stays in the worktree.
- The Operator sets a stopped run going. Its agent has gone or sits at the limit menu. A changed file can be yours, so workshop puts nothing back. Any change stops the run again.
- The checkout has gone. Workshop reads the branch instead, and a new commit stops the run.
- You or the Principal set the run going from some other stop. Workshop doesn't look. A new agent takes the worktree as it is, so check it first.

Only you clear a stop for files a read-only step changed. Look at the files, then retry on the board or run `workshop retry <repo>/<key>` in your own terminal. You can use `workshop decide` in both places too.

At that stop, workshop refuses these commands from the Principal or a workstream Lead and changes nothing: `decide`, `retry`, `override`, `answer`, `send-to`, `note`, `rethink`, `resume` and `start`. It refuses `decide` even where the Principal passes on your answer. For a Lead, its own settings refuse `note`, which clears no such stop.

A Claude session that workshop can't read counts as the Principal. So does `! workshop retry` typed in the tab of the Principal.

A prompt to a read-only step can fail to send. A retry then sends the full prompt again. If the retry has a note, workshop adds it to that prompt.

Before workshop sends that prompt, it marks it as sent and saves the run. A process kill can end the tick right after the send, or herdr can fail to answer. The next tick then follows the same agent. Once that agent ends its turn, workshop looks at what it changed. A talk with you gets no such save.

### A stop for spend

A [stop for spend](cost-and-trust.md#cost) is yours to clear. Workshop refuses the Principal and each workstream Lead the commands it refuses for changed files. It refuses `drop` and `merge-listed` too. An agent can still [clear it on purpose](safety.md#checks-where-the-act-happens).

This covers two more stops at twice the budget. One is from a step that failed. The other is from a step that `workshop note` cut short.

### Saved looks

A timed tick asks the Operator before it takes the lock. It saves what it finds in `looks.json` before it waits. It saves looks at questions, stops and standing decisions. It saves those for reconcile, follow-ups and each feature file too. A tick that gets no lock then loses nothing. The next tick to get one applies them.

A tick that [ends in a pause](commands.md#when-a-pause-ends-the-tick) counts as one that got no lock. The looks it didn't apply stay in the file.

- A saved look isn't asked for again. While a feature file has a saved look, its `consult` doesn't run.
- A look at a question or stop is dropped where its run has moved on. A question asked again in the same words gets a new look.
- Each look leaves the file before it's applied. If a tick is killed while applying one, that look is lost. It can't apply twice.
- With the Operator off, its saved looks are dropped, rulings on plan clashes too. A file that can't be read, or has another format, is dropped too and logged.
- The log of events gets `looks_saved` when a tick gets no lock. It gets `looks_used` when a later tick applies saved looks. Add up the count on each by week to see the reads saved.

### Chores the Operator does alone

`act` under `[operator]` lists the chores the tick does for you. Only a fix at [the review cap](#the-review-cap) makes a model call. The words are `fix`, `install`, `merge`, `merge-finished`, `resume` and `work_items`. The list is empty by default. Any other word stops each command at startup. Each `fix`, `merge` and `resume` logs a `operator_acted` event with its PR or step. The log of the board shows those events.

- `fix` also sends a run back to work at [the review cap](#the-review-cap).
- `fix`: a conflict fix on an open PR pushes once `qa` passes. It skips "Push it". A fix that changes check config still waits for you. A fix on a stacked PR waits too. That is a stack workshop built or one GitHub lists. Where workshop can't read GitHub, it waits. Someone else's push and three spent pushes stop it as before.
- `merge`: your go on a PR lasts through workshop's own conflict fix. The tick merges the PR at the head of the fix once it is green. Every rule of `M` holds. The repo has to [allow the merge without you](../../plugins/workshop/workshop/features/without_me.md). The go ends where the fix starts from a commit you didn't see. It also ends where someone else pushes while it waits. Take `merge` out of the list, and a go held for a fix ends.
- `merge-finished`, with `merge`: the tick [merges finished, green drafts](../../plugins/workshop/workshop/features/merge_by_tick.md) that the repo allows. It merges a GitHub stack whole [once each layer passes the rules](../../plugins/workshop/workshop/features/merge_by_tick.md#a-stack-on-github). That section says when it leaves one to the Principal. Each merge by the tick logs `merged_by_tick`. Without both words, it merges none.
- `install`: the tick [installs a new `main` of workshop](../../plugins/workshop/workshop/features/install.md) once its checks pass. You get one notice for a commit that fails to install. The tick can also [go back](../../plugins/workshop/workshop/features/install.md#two-crashes-in-a-row) after two crashed ticks in a row on a commit it installed.
- `work_items`: the Principal may close and comment on work items and PRs without asking, with `gh issue close`, `gh issue comment`, `gh pr comment` and `gh pr close`. Its brief says to start each comment with your `comment_prefix`. The tick does no work for it and nothing is logged. Merges through `gh`, reviews and deletes stay refused, and so do `gh pr close -d` and `--delete-branch`, and `--delete-last` and `--edit-last` on a comment. Run agents and Leads keep all four rules. Close the Principal and open it again to pick it up.
- `fix` and `merge` together: `M` on a PR that conflicts starts the conflict fix. Your go waits for it, with or without `watch`.
- `resume`: a step that held on the usage limit runs again a minute after the reset, or sooner on an [early reset](safety.md#limits). The reset comes from the refusal in its transcript. Where the transcript ends on the notice of the limit alone, it comes from the week in `claude-usage.json` at 100%. A step held for any other reason stays yours. It waits while the throttle holds steps, and runs once for each reset. An early start does not use that up. The Operator leaves such a stop alone. Where the agent left a question open, the step stays yours. Where a rule stops a cut-off step, that stop stays yours.

### The review cap

A run stops when `ai-review` says `CHANGES_NEEDED` after its last round. With `fix` in `act`, the Operator reads the open blocking findings. Where each one names a fix, it retries the run with a note of them all. The work item gets their ids alone, as anyone may read it.

It retries where the report allows a pass too, as it never passes a review. Each retry gives a fresh set of rounds. The run budget still holds.

- It does this twice for a run, and your own retries don't count.
- A high-risk run gets no look and no retry, so the stop stays yours. Such a run also waits for you on a conflict with the PR below. A run is high-risk where its cell ends in `-high`. So is one whose rating or work item label is `high`. Where nothing says `high` and the work item can't be read, the tick asks again.
- It leaves you a stop with a finding on scope or design. The same goes for a report it can't read findings in. The board says why.
- Each retry logs `operator_retried`, and `operator_acted` with `act` as `fix`.
- You still clear a stop at a round cap in `security`, `proof`, `qa`, `ci` or `reply`.
- The `[operator]` settings `enabled` and `stops_usd` apply. So does the wait after a usage limit.

### Reconcile on merge

A build whose work item is in a workstream (a split design, or a stack) is asked to add `## Others rely on` to `build.md`: the names, shapes and behaviours a sibling could rely on. When such a part first merges, the next `tick` makes one model call about it, outside the lock, unless no sibling is left open, which costs no call. It reads the design, what the build wrote (`## Decisions I made`, `## Departures`, `## Others rely on`), the PR's changed files and, where there's no `## Others rely on`, its diff cut to a cap, and the text of each open sibling: its `work-item.md` where its run has one, else its work item on its tracker. The `work-item.md` of a part also lists the `interface` entries logged for the parts below it, and logging one writes `work-item.md` again for each open work item above that part. What the work items before it agreed is left out of the text a sibling is judged by, and so is the design unless the sibling builds on the part that merged. It is also shown each other part's state: merged (with its PR), open and stacked on which work item, or not started and planned after which. A part is open unless its run has merged, and a merged part's text is never read or proposed for.

- It adds log entries to the workstream's record where the build differs from the design: `interface`, `order` or `scope`. The log only grows.
- It proposes a note for a sibling only where it quotes a sentence of that sibling's work item that an entry makes wrong. A proposal whose quote isn't in the text it was shown, or that names no entry, is dropped, and so is anything that looks like a secret.
- You're notified, and `workshop status` counts the cards. `workshop reconcile` shows each with the quote, the change and the log entry. `apply <number>` adds a "Since the design: ..." note under its own heading at the end of the sibling's work item on GitHub or Jira, naming the merged work item and PR, and a second apply for the same merge replaces it, while one from another change to the same layer is kept beside it. The design in the work item is never rewritten. A sibling with a run that hasn't ended, one in review too, gets its `work-item.md` written again, and its next prompt says so, work you send back included. A step that's working isn't interrupted. `skip <number>` writes nothing outside workshop's state folder.
- Only a merge after the pass first ran counts, and each merge is looked at once. A look the usage limit refuses waits for the reset. It waits while `hold_steps` holds. A merge of a work item in no workstream costs nothing.
- Cards are in `workstreams/reconcile.json`, which agents can't write. Its spend is logged as `reconcile` on the merged run.
- **A layer that changed.** The same look runs when a layer's PR gets new work and the layer above moves onto it: the `restacked` event, or the `conflict` event, which doesn't wait for the conflict to be resolved. It reads the lower layer's newest report and the diff between the commit the upper layer sat on and the new one, cut to a cap, asks what changed since that commit, so it needs no recorded design, and is shown what the log already holds for that layer. One push is one call, however many layers sit above it, and a move where the lower layer's own change is the same, such as one that took in its base or only moved onto its own lower layer, costs none. A restack caused by the layer below merging makes no call, as the merge's look covers it, and a layer looked at for a restack is looked at again when it merges. A card says the layer changed, not that it merged. An entry the log holds already isn't logged again, and a card you skipped isn't proposed again with the same quote and change.
- **A layer closed or dropped.** The record gets one `scope` entry saying that part was dropped, with no call. Only a close or drop after the pass first ran counts, as with a merge. The layer above stops under Needs you as before.
- **Where the layer above starts.** Once the layer below merges and the layer above moves onto the base, its `work-item.md` is written again without an `apply`, as only the branch it starts from changed, and its next prompt says `work-item.md` changed. A fresh agent, such as the one that resolves a conflict, leaves that line for the agent that read the old `work-item.md`. If the work item can't be read, the move stands and the failure is logged.
- `[reconcile]` in `config.toml`: `enabled = false` turns it off, `model` (default `claude-sonnet-5-5`) and `daily_usd` (default 5, the same as under `[operator]`) cap it.

### Follow-up work items

When a run merges, the next `tick` makes one model call about its findings, and drafts a work item for each unfixed finding of the kinds below. From `security` it takes a `note` the run accepted and a `pre-existing` finding still open. From `ai-review` it takes only an open `pre-existing` finding. A `pre-existing` finding that [the check of its label](../../plugins/workshop/workshop/features/pre_existing.md) turned `blocking` gets no follow-up work item. Nor does one that workshop filed or linked a work item for during the run. The call reads the findings, the review reports and the open work items of the repo. It writes `title`, `problem`, `where` (`file:line`), `fix`, `test`, `size` (`S`, `M` or `L`) and `risk` (`low`, `medium` or `high`), and the key of an open work item it repeats.

- A follow-up work item that repeats an open work item is left out. A key that names no open work item changes nothing, so the follow-up work item stays.
- Nothing is drafted for a repo while any of its work item sources can't be read. A finding gets one follow-up work item.
- A run that answers comments on a PR can find an old fault. It files no work item for it where workshop filed [the work item of the PR](../../plugins/workshop/workshop/features/pre_existing.md#a-run-on-an-old-fault-files-no-new-work-item) for one too. When the run that opened the PR merges, workshop writes a follow-up for that fault. It does so even if you stopped or dropped the run that found it. `workshop follow-ups` lists it under the work item of the PR. The other findings of a run on a PR get no follow-up.
- For each fault held back, the call also reads [the text workshop saved](../../plugins/workshop/workshop/features/pre_existing.md#old-faults-that-wait-for-a-follow-up). If workshop can't read `waiting-faults.json`, the next `tick` tries again.
- Only a merge after the feature first ran counts. The first `tick` marks the start.
- `workshop follow-ups` lists the follow-up work items that wait, and `--json` lists every one with its `state`: `waiting`, `filed`, `skipped` or `refused`, with `work_item` or `why`. They are under the key `drafts` there. `workshop status` counts the waiting ones.
- You get a notice when workshop drafts them.
- `file <number>...` files each pick like the work item of its run, but never with the delivery label and never queued. A Markdown inbox gets the file in `held/`. Filing a number twice files one work item.
- On a public repo, a follow-up work item that holds a secret, a path under the home folder or an email address is never filed. Its state is `refused` and `why` says what it held.
- With no live run, the Principal asks about follow-up work items. It asks one multi-select question for each run. It then runs `file` for the picks. While a run is live, it names them in its reply.
- Follow-up work items are in `follow-ups.json` in the state folder. `[operator] enabled = false` turns them off.
- The spend is logged as `follow-ups`. `[operator] follow_ups_usd` caps it for each day, 2 dollars by default. One call can go over the cap. Once the cap is spent, or set to `0`, `tick` leaves merged runs for later. It takes them up on a later day or under a higher cap.

Escalation, which asks you to reopen the design after enough deviations, is a later layer.

### The Lead

A Claude session for one workstream, briefed from its record on each start: the design, where each part stands, the work items in order and the log. It answers questions about the whole design and drafts realignments and sibling edits as text for you to paste. It changes nothing without your go, and writes to no work item. It is off for every workstream until `workshop workstream on <[repo/]key>` turns it on for that one. `workshop workstream open <[repo/]key>` opens it in a tab of its own, with a fresh session each time, so it never carries an old briefing. The work item can be any in the workstream. The session takes the name of its tab, such as `Lead repo--DE-1`.

It never builds from its chat. It names a change and waits for your go, then sends it on as [the Principal](#talk-to-the-principal) does.

It keeps [a wait](../../plugins/workshop/workshop/features/principal_wait.md) of its own running, which wakes it for the work items of its workstream alone. Once its session holds over 300,000 tokens, it writes a handover file. It then asks you to close its tab and open the Lead again. [The wait](../../plugins/workshop/workshop/features/principal_wait.md) says when it gives no warning of the size.

- It runs on Opus with the connectors of the Principal and a deny list of its own. `[principal] allow` lifts nothing on it, but `[agents] allow` does. A write tool on one of those connectors isn't refused.
- It is refused `follow-up`, `reset-auto` and every `workshop` command that acts for you, but `start` and `wait`. It is refused `tick` and `advance` too. So are `ci`, `size`, `sample`, `refresh`, `doctor`, `lead`, `pr-context`, `open-board`, `session-token` and `stats --share`. After your go it may run the plain forms of `herdr agent start` and `herdr agent prompt`, which can type into any agent. A flag such as `--session` is still refused on both. Other ways to type into a `herdr` pane are refused, with or without a flag. Only its brief makes it wait for your go. Wide process kills are refused too.
- It is refused each Bash command that holds `WORKSHOP_VIA` or `CLAUDECODE`, as the Principal is. The board marks your commands with `WORKSHOP_VIA`. [Claude Code marks its own with `CLAUDECODE`](../../plugins/workshop/workshop/features/without_me.md#how-workshop-knows-a-command-is-yours). A `grep` for either word is refused too.
- It is refused `git push`, the `gh` writes a run agent is refused and writes to issues. `GH_READ_ONLY` in `plugins/workshop/workshop/tools.py` lists more, and `GH_NOUNS` there lists the ones refused whole. `gh auth status` runs, but not with `--show-token`, `-t` or a group of flags such as `-at`. `gh auth git-credential` is refused, and so is `gh api` with a flag before `api`. A `-R` or `--repo` flag doesn't get round a refusal. All of `gh` is refused behind `env`, `sh -c`, `bash -c`, `bash -lc`, `zsh -c`, `workshop suite` and a full path, reads too. A `gh` alias you already have still gets past. So does a script.
- It is refused Bash writes and `Edit` anywhere in workshop's state and config folders. A script, `python3 -c` or a write in `~/.herdr/worktrees` still gets past.
- Its spend is logged as `spent` on the workstream's first work item, under `lead`. Its `minutes` add up the gaps between turns in each session, subagents included. A gap over 15 minutes is left out. A turn on a model with no price leaves `usd` empty. It counts toward the cap at the dearest rate. The cap, `on ... <usd>` (a number over 0, default 5), counts only that spend, and a new claim of the work item doesn't reset it. A refused start says what was spent and the cap, and raising the cap lets it start. The cap blocks starts only: an open session can pass it. Its spend is shown with the work item's but isn't in the run's `max_usd`, and it isn't in the Operator's or reconcile's `daily_usd`.
- It doesn't start while the throttle holds new work items or steps, and gives the throttle's reason. Opening it again goes to the session that's open, whatever the hold or the cap. A session is found through its pane: one gone lets a new start, and one herdr can't answer for blocks it.

### Talk to the Principal

`L` on the board (`L chat` in the footer) or `workshop lead` opens the Principal beside the board, with a Claude session to talk to. Ask it what is going on, what to do next or to fix a stuck run. It reads the state and runs `workshop` commands for you, and asks before it posts or touches preprod or prod. It merges only what [the settings of the repo](../../plugins/workshop/workshop/features/without_me.md) allow. With `work_items` in `[operator] act` it closes and comments on work items and PRs without asking, each comment tagged. `workshop lead` and the herdr action do the same. A second press goes back to the tab. The session is named `Principal`, so your other Claude sessions can find it and message it. `[principal] name` sets another name, and the tab stays `Principal`. Closing it loses nothing: the next one picks up the last talk, or starts from an unused handover file. The first time, Claude asks you to trust the folder. With `[github] lead_token_file` set, the `gh` and `git` of it and of each Lead use that token in place of your login ([Safety](safety.md#a-token-that-cant-act-as-you)).

As its chat opens, the Principal runs `workshop catch-up`. It tells you [what happened since you last spoke](../../plugins/workshop/workshop/features/catch_up.md). Then it names three [open decisions](../../plugins/workshop/workshop/features/asks.md), each with its recommendation. They are the ones that hold up the most work items.

It asks one at a time, with three options. It acts on your answer before the next.

`workshop lead` keeps the old name of the role, as open sessions and deny rules use it.

After that, its rules let it write to you for two things only. One is a decision that is yours. The other is a step you can take right then, with its exact command or click. It does the checks behind each one first, and never offers work that isn't ready.

Before it says that nothing waits on you, it reads [the now and next page](../../plugins/workshop/workshop/features/page.md). It adds to that page any step that workshop can't see, such as an upload.

It still answers what you ask and catches you up when you come back. It says when a mistake of its own affects you. A look that finds nothing for you ends in one short line.

Set `[principal] remote_control = true` to reach the Principal from your phone. The setting is `false` by default. If the Principal is open, close it and open it again.

A restart can make a new session, so open the newest `Principal` on your phone. Remote Control stays off for Leads and the agents of a run.

The Principal keeps [a wait](../../plugins/workshop/workshop/features/principal_wait.md) running in the background, which uses no model. The wait ends once something needs the Principal, and the Principal acts on what it prints. Every hour the Principal reviews its own work. Once its chat holds over 300,000 tokens, it writes a handover file and starts a fresh chat from that. `workshop lead --fresh` refuses for 30 minutes after you last wrote in the Principal chat. It also refuses while a question from `workshop ask` is open, or where it can't tell. To restart anyway, ask the Principal to add `--now`.

While a run is live, a hook refuses the Principal [a question dialog](../../plugins/workshop/workshop/features/question_guard.md). An open dialog would stop the Principal until you answer. The Principal puts the decision on the list of `workshop needs-you` instead. One box still opens: the one for a work item to queue or a gate to settle. Ask for either in the chat, and [your click](../../plugins/workshop/workshop/features/without_me.md#queueing-on-your-click-in-the-principal-chat) in that box is the go. [A go you type](../../plugins/workshop/workshop/features/typed_go.md), such as `queue #12` or `merge #12`, needs no box. Set `[principal] block_questions = false` to let other boxes open too. A change to it works at once. A tab keeps the hooks it opened with, so reopen it after an update.

A deny rule reads a short path from the folder the Principal started in. So a hook stops a Bash call with a short path after a `cd`. It gives the full path to send.

The hook checks `sed`, `cp`, `mv`, `rm` and redirects, in the chat and its `Agent` helpers. A call it can't read goes on to the deny rules.

The same hook stops `workshop doctor` in the foreground, so you aren't kept waiting. The Principal runs it with `run_in_background` set to `true`. Calls from `Agent` helpers pass, as do calls that only name it and calls the hook can't read.

The first use of each command that acts is stopped once too. The Principal then reads [what that command does](../../plugins/workshop/workshop/features/first_use.md) before it sends the call again.

The Principal never builds from its chat. A code or doc change in a repo goes to a work item and a workshop run. Where no work item fits, it opens a worktree with `wt-open` and starts an agent there. It watches and unblocks that agent. Reading, checks and surveys stay with it, and it proposes a work item for what slows delivery.

Its rules are in `principal-chat.md` in the plugin. Workshop writes them to `~/.local/state/workshop/principal/CLAUDE.md` each time the tab opens. [A trial of a shorter start](../../plugins/workshop/workshop/features/short_start.md) can move some of them to files under `.claude/skills` in that folder. The Principal runs on Opus, in your own permission mode, with the same deny list, but for `gh issue create`, `new` and `edit`, which it may use. It has no connectors unless `[principal] mcp` names them, by URL or by name as a step's `mcp` does. `[principal] allow` lifts deny rules for it: each phrase, such as `gh pr merge` or `git restore`, lifts every rule that holds it. Reopen the tab after a change. It gets all of their tools, writes included, and they stay after a resume. It reads workshop's state and config folders, `~/.herdr/worktrees` and `~/.local/state/lead-handover`.

The rules of the Principal say to start each helper where it works. The helper then reads each short path from that folder. Where the Principal can't do that, it gives full paths. A task with full paths can look like this:

```text
Work in <folder>. Use the full path for every file and folder.
Read: <full path>
Write: <full path>
Task: <what to do and what to report back>
```
