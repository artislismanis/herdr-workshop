## Merges by the tick

The tick merges the draft of a finished run, so it doesn't wait for you or the Principal. It needs `merge-finished` and `merge` in `[operator] act`, and the size and risk in [`without_me.merge`](without_me.md). Without both words, the tick merges nothing and asks GitHub nothing for this. `workshop doctor` says whether it is on. Your own waiting merges still finish.

Each merge goes through [the rules for a merge without you](without_me.md). The tick also needs these:

- Each check on the PR has passed, and none the base requires is missing. The tip of the base must have passed too, or be [proven](install.md#a-proven-commit) with no red check.
- At low risk, the head is the commit the run pushed, or an AI review passed on it. A head that a reply run pushed [gets one](#a-head-a-reply-run-pushed).
- At medium or high risk, an AI review passed on that exact commit. That is `ai-review` in a run on the PR, a second AI review or a [second check](second_check.md).
- Where the repo sets `second_check` for the risk, that check says `safe` for that exact commit.
- At any risk, the `ai-review` of a reply, CI fix or conflict fix run doesn't count. Such a run reviews its own commits alone.
- At any risk, a review has read the work of each agent on a conflict. That is each `restack` step. It is also each agent step without `read_only` while a conflict fix is under way. A fix at `ci` ends once its merge is pushed. A `fix-conflict` run counts as a fix until it ends. An `ai-review` that passes later clears the hold. An independent `PASS` or a `safe` second check on that exact commit clears it too. For its own conflicts, the `ai-review` of a reply or fix run does count.
- No second AI review of that commit says `CHANGES_NEEDED`.
- Any second AI review the run asks for has given a verdict.
- The PR has no open thread.
- Every other run on the PR has finished, with nothing unsent or unpushed. See [when a reply run has nothing to send](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr). One that a second AI review started also needs [its comment on the PR](late_findings.md).
- No [shared hold](#shared-holds) applies, and no stop names the work item or the PR. Gates, stops and questions are in the [list of decisions](asks.md). A work item key that is a bare number counts only as `#3` or `<repo>/3`. A plain `3` holds nothing. A follow-up work item holds nothing.
- In a repo with `watch` on, the watch has looked at [each comment it answers](#a-comment-the-watch-hasnt-heard).

The tick checks all of this before the PR leaves draft. It checks all of it again right before the merge. An open offer to merge after a clean second AI review of that commit holds nothing. Once the head moves on from the commit the run pushed, an older offer holds nothing. The offer to review the draft yourself holds nothing either.

Last, the tick reads the events and the comments of the PR on GitHub. It waits where it can't read them. It reads the comments only in a repo with `watch` on.

A review stays good where the tick's waiting merge brings in the base cleanly. It also holds over a [merge that workshop put on record](early_update.md#what-still-holds). That is a merge of the base before a push. Any other merge of the base before the tick starts needs a new review, as does a conflict fix.

One PR merges at a time in each repo. None merges until the checks on the base have passed, or its tip is [proven](install.md#a-proven-commit) with no red check. While a merge waits, the tick looks at no other PR in that repo. `workshop status` then says `another merge in this repo goes first`, unless a PR has a reason of its own. The event log records each merge as `merged_by_tick`. Its `tip` says `waited` where the checks on the base had passed, and `proven` where the merge didn't wait for them.

With `merge_together` on, [a trial](merge_together.md) merges up to four PRs at once in place of these single merges. No other merge starts in that repo while a trial runs.

A hold is the one exception. A waiting merge gives up its turn while a hold stops it, such as an open question from the Principal. The next PR can then merge first.

Once the hold clears, the tick tries the merge again. On a branch workshop has updated, it keeps the saved merge for that. A new merge would need a new review.

After workshop merges, GitHub can give the old tip of the base. The next PR waits until the tip has that merge in it. After 10 minutes the tick takes the tip as it is.

As a run ends green, [`merge-soon`](merge_soon.md#as-a-run-ends) or a tick at work picks its PR at once. After the tick merges a PR, it picks the next one in the same turn. After `M`, `workshop merge` or `merge-listed`, `merge-soon` picks it. After a merge made elsewhere, the next tick does. Once each check of a waiting merge has passed, `merge-soon` starts it within a minute. On a proven tip with no red check, `merge-soon` waits for the checks of the PR alone.

### Shared holds

These five holds stop the tick and the Principal alike:

- An open gate names the work item or the PR.
- An open question from the Principal names the work item or the PR.
- You cancelled the merge of the PR with `workshop merge-cancel`. A new commit doesn't lift this. A new go from you does.
- A `security` step on the PR was passed by hand, or went past with `send-to`. No later pass or restart lifts this. It holds a new PR from the same branch too.
- Workshop [can't read a run file](../../../../docs/reference/run-files.md#a-run-file-that-cant-be-read), in any repo.

None of them stops your own go, with two exceptions. Where a conflict fix follows your go, a `security` step passed by hand ends it. A run file that workshop can't read stops your go on any PR. A stop holds the tick alone, as does [`workshop hold`](hold.md) on a run. In a stack, a hold on one layer holds each layer above it. The gate of a run doesn't hold the `merge-listed` of that run.

The tick and the Principal give the same reason. A new merge by the Principal is refused. A saved one waits, gives up its turn and goes in once the hold clears. `workshop status` and the board say what holds it. The Principal can pick that merge with `workshop decide`. The command then says to press `M`.

A link to a PR on GitHub has more than one spelling, such as `pull/09` or `www.github.com`. Workshop puts them all in one spelling before it checks or saves the merge. The holds and an order from `merge-after` then stop the PR, and that order stops your own go too.

In that spelling, the host has plain letters, digits, `.` and `-` alone. The owner and repo can have `_` too, and the number has digits alone. Workshop refuses any other form as `not a PR link`.

`workshop pr`, `reply`, `fix-ci` and `fix-conflict` save the link in this form too. They keep the owner and repo as typed. They name the run by the plain number. Workshop matches a run to its PR however the run spells the link.

A run at work on the PR ends a saved merge, however the run spells the link. A review doesn't end it. Nor does the run that listed the PR, or a conflict fix your go waits for.

Take a PR that no run opened. A gate or question holds it where it has the URL or `#number`. The same goes for a work item that GitHub says the PR closes. [A go you typed](typed_go.md#a-merge-you-type) for the PR leaves that work item out where the author has no part in the repo.

A merge by the Principal stops where `cancelled.json` or `asks.json` can't be read. A missing or empty `asks.json` means no open question. The tick reads a broken one that way too.

### A comment the watch hasn't heard

[The watch](../../../../docs/how-to/review-a-pr.md#keeping-a-pr-green) starts no reply while a fix or a review works on the PR. A comment can come in then.

The PR waits until the watch has looked at that comment. `workshop status` says `the watch has yet to look at a comment on it`.

The wait ends once the watch starts a reply run. That run holds the PR like any other. Where it fails to start, you are told and the wait ends too. The wait also ends where the watch leaves the comment to you, or stops for that PR.

These hold nothing here, as the watch answers none of them:

- A comment from your own login, which workshop posts under too
- A comment from someone with no write access, or from a bot you didn't name. Where the repo sets [`steers`](../../../../docs/reference/safety.md#whose-comments-steer-a-build), that list counts in place of write access
- The text of an approval
- A comment made before the watch began

[Some things keep the watch from starting a reply](../../../../docs/how-to/review-a-pr.md#keeping-a-pr-green), such as an edit in the checkout that isn't committed. The PR waits that long too.

A clean merge of the base on GitHub doesn't stop a reply. The watch brings it into the checkout, then starts the reply. That reply ends the waiting merge.

A reply that pushes nothing then leaves the PR to the Principal. That is because no review has read the updated commit.

Your own go never waits for the watch. Workshop refuses a `workshop merge` by the Principal until the watch has looked. One that already waits for checks goes on waiting.

### The next PR catches up early

The next in line can catch up while the checks on an unproven tip of the base still run. Where it [has to catch up](../../../../docs/how-to/deploy.md#deploy), the tick brings its branch up to date. The PR stays a draft until its own checks have passed. The tip of the base must pass too, or be proven with none red.

A PR that needs nothing from the base gets no update. It waits for the base alone, and no later PR goes past it.

Only a PR that passes every other rule on this page gets this. One with an open thread, asked changes or a missing approval gets no update. Nor does a stack, or any PR where a check on the base failed.

Some required checks start only when a PR leaves draft. They don't stop the tick from marking it ready. It then waits for them.

A push by someone else ends the wait, and the next PR gets the turn. [What is left to the Principal](#what-waits-and-what-is-left-to-the-principal) then applies. A push that only merges the base in cleanly keeps the wait.

### An update whose checks fail

The checks of a PR can fail after the tick updates it. The tick then looks at the checks on the base commit that came in. Proof doesn't count here, as only the checks on the base show who is at fault:

- They passed: the failure belongs to the PR. The tick gives the merge up and tells you.
- They failed: the merge waits, and `workshop status` says why. Once the base is green, the tick updates the PR again. That update doesn't count towards [the limit of three](../../../../docs/how-to/deploy.md#deploy).
- They are running, missing or cancelled: the merge waits for a green base too. The next update counts.

The base can also turn green after a rerun of its own check. The PR isn't blamed for that where one tick saw both red. Otherwise the failure belongs to the PR.

Where the base has a new commit, the tick updates the PR. That update doesn't count. Without a new commit, it reruns the failed checks of the PR. It does so once for each head, after the other checks end.

A second failure belongs to the PR. The tick then gives the merge up. Where GitHub refuses the rerun, it gives up too and says why.

The tick reruns only [GitHub Actions runs](../../../../docs/reference/pipelines.md#a-red-check-the-base-doesnt-require) in the repo of the PR, on its newest commit. Any other red check needs a rerun by hand, such as one on Azure Pipelines. With one of those, the tick reruns nothing. It gives the merge up and says why.

To merge a PR the tick gave up here, rerun its red checks by hand. Once they pass, give [a new go](#your-own-go).

Before it starts a merge, the tick [tries each pair of green PRs for a clash](merge_clash.md). After [a trial of PRs together](merge_together.md#results) fails, its PRs merge one at a time. The PR at fault then fails here.

### A head a reply run pushed

A reply run can push a head that no full review has read. At low risk, a fresh agent reads the whole PR at that head. It works as the [second AI review](../../../../docs/reference/workflow.md#the-path-of-a-work-item) does.

The [cell](../../../../docs/reference/pipelines.md#pipelines) of the PR needs no `second_ai_review` for it. A pass lets the tick merge. Where the repo sets [`second_check`](second_check.md) for the risk, no such review starts.

The review starts where the tick could merge the PR after it. It waits for a free slot and while a merge of this PR waits. A hold, a reply or a fix at work delays it too.

An open thread, asked changes or a missing approval also delays it. The Principal gets the PR until the cause clears, and the review starts then.

This review gives no verdict unless its checkout is at the head the reply pushed. The first review that the cell asks for reads any head. The tick can start a new review over one that stopped. It doesn't where the old review left changes in its checkout.

- A push by a person, a CI fix or a conflict fix gets no review.
- Such a push during or after the review leaves the PR to the Principal.
- A reply or fix that ends the review and pushes nothing leaves the head due.
- A failed start or a missing verdict gets no second try at that head.
- A review you stop or drop isn't started again at that head.

### A stack on GitHub

The tick merges a whole stack at once, or none of it. That is each open PR from the lowest to the top one. The tick holds each layer to the rules on this page. It also stops where your clone has a tag or local branch named [`origin/<branch>`](../../../../docs/reference/safety.md) for a layer.

A later tick makes the merge, once the checks of each layer have passed. `workshop status` names the layer that holds the stack. You are told of a failed merge once for the whole stack. A new head on a layer that is a draft gives a new try.

The tick leaves the whole stack to the Principal where a layer is on [the list for the Principal](#what-waits-and-what-is-left-to-the-principal). One such layer is one you marked ready, or one with no finished run. The tick does the same where:

- Someone pushed to a ready layer while no merge waited.
- A layer is behind its base. The tick updates no branch in a stack.
- Someone closed a layer without a merge, below one that is open.

The tick checks the whole stack before the first layer leaves draft. It does so on each tick while the merge waits. It does so once more right before the merge. It gives up the whole stack and tells you once where:

- Someone changed which PRs are in the stack, or their order.
- Someone pushed to a layer.
- A layer left draft and the tick didn't mark it ready.

The tick then leaves the stack alone until a draft layer gets a new head. A PR added to it later gives no new try, even if GitHub was offline at the time. A PR whose merge failed also holds a stack you then build on it.

A cancel on any layer ends the waiting merge of the whole stack. So does your go, where it names the head of that layer or no commit.

The tick gives GitHub the head of the top PR alone. GitHub doesn't document what a push to a lower layer does in the last second. Such a push can merge unread.

### What waits and what is left to the Principal

The tick waits and tries again while the items below hold. It tells nobody, unless a merge under way fails as said further down.

- A check on the PR has not passed.
- A check on the base is red.
- The tip of the base is not [proven](install.md#a-proven-commit), and its checks haven't all passed.
- A check the base requires has not started on the PR, once it has left draft.
- The PR sits on a lower layer or has a `merge-after` order.
- Another run on the PR has not finished.
- The watch has yet to look at [a comment on the PR](#a-comment-the-watch-hasnt-heard).
- The review of [a head a reply run pushed](#a-head-a-reply-run-pushed) is due or running.
- A [shared hold](#shared-holds) applies.
- A stop names the work item or the PR.
- GitHub is offline.
- GitHub keeps failing as the tick [marks the PR ready](#a-fault-as-the-tick-marks-a-pr-ready).
- Git can't compare the files of an update in your clone. The event log says why. A merge still waiting after 60 minutes is given up, and you're told.

Where the checks on a held PR have passed, `workshop status` says why in one `unmerged` line. A lower layer, a `merge-after` order or a cancel gets a PR the line anyway. So does a ready PR with no mark from the tick at its head. A commit the tick tried and didn't finish gets one too. Each tick writes these lines afresh.

Where a check on the base failed, the line says which: `main is red: ci failed`. Where the tip is not proven and a check is running, missing or cancelled, it says `the checks on main haven't all passed`.

These are left to the Principal, also without a notice:

- A [stack on GitHub](#a-stack-on-github) with a layer on this list.
- A Dependabot PR.
- A PR with a release step that starts [`Before the merge`](release_steps.md). Other release steps let the tick merge.
- A PR that conflicts.
- A PR whose `ai-review` you passed by hand, or went past with [`send-to`](../../../../docs/how-to/send-work-back.md#sending-a-stopped-run-on).
- A PR someone else pushed to, with no review of that commit.
- A PR with an agent's work on a conflict and no `ai-review` since. An independent `PASS` or a `safe` second check on the commit lifts this.
- A PR with no verdict from the review of [a head a reply run pushed](#a-head-a-reply-run-pushed).
- A PR you marked ready yourself.
- A PR that was put back to draft, even where workshop did it after your review.
- A PR no finished run delivered.

A PR that changes a [key file](key_files.md) is left to you, not the Principal. The same goes where workshop can't read its list of files in full. In a GitHub stack, a key file in one layer holds every layer. Neither the tick nor the Principal merges any of them. The tick holds such a PR once the checks and reviews pass. An open thread, asked changes or a missing approval on its draft gives you no notice of a failed merge.

A stack workshop built with `stack = true` is no GitHub stack. The tick merges it from the bottom, one PR at a time.

An open thread, asked changes or a missing approval on GitHub is a failed merge. It isn't one while [a reply push](#a-head-a-reply-run-pushed) waits for its review to start. A failed merge is told once, with its reason. Where the merge was the tick's own, it leaves that PR alone until its head changes. A new head gets a new try while the PR is a draft. The mark of the tick on a ready PR holds at that head, and at one the tick pushes. After any other push, the Principal gets the PR. You are told too where one of the rules for the Principal turns true later. That holds while a merge waits for checks. It also holds once the tick has marked the PR ready.

Once the tick has marked a PR ready, you are told of a failed check. You are also told if checks it waits for run too long. The tick then gives up, after the same time as any waiting merge.

Where GitHub reads a PR as merged, the tick counts its merge as done. That holds even after an error. Where GitHub can't be read then, the tick records the merge once it can.

### What a held PR costs

The tick remembers three kinds of PR and asks GitHub nothing more about them:

- A PR that was put back to draft.
- A PR from Dependabot.
- A PR that has left draft with no mark from the tick.

Such a PR keeps its last cell. It keeps its reason and its `unmerged` line until it merges. It never holds up another merge in its repo. It gets no review when a reply run pushes a new head. It still gets the first review that its cell needs. `M` and `workshop merge` still merge it.

Outside a stack, any other held PR costs five calls a tick at most. That holds while nothing changes. A PR may wait only for [the watch to look at a comment](#a-comment-the-watch-hasnt-heard). It costs one call more, plus one for each person who commented. A PR or a base with over 100 checks gets a full read every tick.

One call reads the PR, its base and its issue. The others read the labels, the stacks and the rules of the base. Where nothing in them changed, the tick uses the answers it saved last time. It never acts on a saved answer. It also keeps its record of the PR as it is, such as when a fault began. Before an act or a change to that record, it reads GitHub afresh. It also does so after a failed read.

### A fault as the tick marks a PR ready

GitHub can answer with a short fault, such as HTTP 502. The tick then makes up to three tries in all, within seconds.

If each one fails, the next tick tries again. You get no notice, and `workshop status` has the fault as the reason.

After 60 minutes with such a fault on each tick, the tick gives the merge up. You get one notice. A tick without a fault starts the time afresh.

On a 4xx answer, the tick gives the merge up at once and tells you.

A PR can leave draft despite the fault, so the tick reads it after each one. A PR that left draft has the mark of the tick. If the read fails too, a later tick reads it again.

Your own go gets the same tries. If each one fails, workshop refuses the go and says why.

### Where the board lists it

Each tick saves what it made of each finished PR in `landing-verdicts.json`, in the state folder. The board sorts by that file and asks GitHub nothing.

- **Merging by itself**: the tick waits and tries again, except where the next bullet applies. The row says what it waits for. Red checks stay here too, as `checks red`. A PR stays here after one failed read. A second failed read in a row moves it to Needs you. An offline GitHub or a passing fault never does that. A PR under Needs you stays there after a failed read. A failed read of the events or comments of the PR counts the same.
- **Needs you**: a draft or a PR the tick marked ready is here once it is left to the Principal. A PR you marked ready yourself is not here for that reason. A failed merge, a cancel or a dropped go puts any PR here. So does a `security` step passed by hand. A PR with a second check that only you can clear is also here. The check counts for a draft and for a PR the tick marked ready. A PR held for a [key file](key_files.md) is here as well, even on a draft the tick never marked. A PR stays here while another in its repo merges first.
- **With the Principal**: while a Principal chat runs, a row under Needs you moves here if the Principal can merge it. See [who settles each one](asks.md#who-settles-each-one).

Without your go, Merging by itself takes only what [`without_me.merge`](without_me.md) allows. That holds whatever verdict the last tick saved. The board goes by the cell each tick saves in `landing-verdicts.json`.

The tick rates finished PRs where it can merge, held ones too. It counts prepare, the labels and the cell of the run. Where it can't read the labels, its last cell stands.

With no saved cell, the board rates the PR from the log. It counts prepare, the labels at the start and a higher run cell. With no size or risk there, the row goes to Needs you.

A work item that finished since the last tick is under Merging by itself. That needs `merge-finished` and `merge` in `[operator] act`, and an allowed size and risk. Where no tick has ended for 15 minutes, each row without your go leaves Merging by itself. It goes to Needs you or With the Principal. That way a stopped schedule can't hide it.

### Your own go

Your go needs an approval where the base asks for one. It also needs one where workshop can't read the rule. Requested changes refuse your go as well. `merge = "admin"` skips the approval and the requested changes. In a stack, the base is the branch under the stack. [The PR list](../../../../docs/reference/work-items.md#prs) says when a PR with no approval shows under Needs you.

A PR with no open PR below it needs no admin right for your go. Higher in a stack, classic protection under the stack calls for one. Without that right, your go needs an approval on each layer.

You give a go with `M`, `workshop merge` or `merge-listed`. The tick may have a merge of the PR waiting. Your go then reads the head from GitHub first. The saved merge of the tick ends where you named that head, or named no commit. Your go then runs like any other. The rules on this page don't hold it.

While [a trial](merge_together.md#while-a-trial-runs) runs in the repo, workshop saves your go. After the trial, your PR goes first in the next one or merges alone.

A go at any other commit is refused as moved. It is refused even where the tick itself moved the head. Where GitHub can't be reached, the go isn't taken, so give it again. After either refusal, the merge of the tick waits as before. A go refused later leaves the PR to the next tick. Where the tick had updated the branch, it leaves the PR to the Principal unless a review passed on the new head.

A go you type in the Principal chat also counts after a clean update by the tick. The merge then [waits for the checks of the updated commit](typed_go.md#an-update-from-the-base-after-you-type-a-merge).

`merge-listed` reads the head of every PR the tick waits on before it ends any of those merges. Where GitHub is offline then, it keeps the list for your next go. Once it takes your go, the run that listed the PRs gets an answer.

GitHub can answer a merge with an error though the PR merged. Workshop then reads the PR once more. Where GitHub says it merged, workshop counts it as merged. Otherwise you get the first error. After a failed read, the PR can still have merged.

`merge-listed` answers the run once each PR has merged or been refused. A moved head can get you asked again first. Workshop saves the answer until the run has it. Where sending it fails, you get an error or a `needs you` notice. While the run waits or is stopped, run `workshop merge-listed <[repo/]key>` again. That sends the saved answer and merges nothing. Workshop drops it when the run next stops or asks you something. Where workshop can't save, read or drop it, the run still stops, asks or gets its answer. Workshop then logs a `check_failed` event. An answer that it can neither save nor send is lost.
