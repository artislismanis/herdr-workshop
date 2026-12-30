## Late findings on the PR

A second AI review can find a fault once the PR is up. A reply run then fixes it, or gives a reason to leave it. Workshop then posts one comment on the PR, with what became of each finding. The comment needs no go from you, but the push can.

The comment goes out on the first tick after the push. Workshop [pushes to a draft unasked, with some exceptions](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr). Any other push waits for your go. The comment starts with your `comment_prefix` and holds:

- Each finding in one sentence, notes too. The commit that fixed it follows, or the reason nothing changed.
- Each step passed with `override` in that run, and who passed it. The reason typed with it stays out.
- How the last test run went.

Each reply run gets its own comment, and no later run answers it.

## Who passed a step

The comment credits you with a pass that came in one of these ways:

- A key on the board.
- A terminal with no Claude session in it.
- A comment on the work item.
- An answer sent with `workshop decide`.

Any other pass goes down as one by the Principal, whichever Claude session sent it. In `passed_by`, the `overridden` event has `person` or `principal`. Its `by` field says [whose words are in the note](note.md#workshop-saves-who-sent-the-words).

## Text left out of the comment

A finding whose summary starts with `Security:` is one line. It says there was a security fault. The commit follows, or that there is no fix. The reviewer has to write that word. If a review forgets it, the fault goes in the comment.

A finding can hold what looks like a secret, a home folder path or an email address. The comment then gives its id and says workshop left the text out.

The comment gives no reason for either of these. Each holds the merge until fixed, notes too.

## When the reply run stops holding the merge

The reply run holds the merge until all of these are true:

- The comment is on the PR.
- Each finding has a fix, or is a declined note.
- [`without_me.merge`](without_me.md) allows the size and risk, and `[operator] act` has `merge`.
- Nothing else [waits for your go](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr).

Otherwise the run waits for you. The tick still needs [a review of the new head](merge_by_tick.md#merges-by-the-tick) to merge it, at any risk.

A declined note is one where the comment gives the whole reason. The agent must also name no commit. A reason that is blank, only full stops or not text doesn't count.

Nor does a reason with text missing on the PR. Workshop sends the first 300 characters, less any denied command or token. It then checks that against the reason the agent wrote.

Findings that workshop can't read hold the merge for your go, fixed or not.

You can start another reply run before you send the replies. Once the comment is up, it gets only the findings that still hold the merge.

## When the tick posts the drafted description

A reply run can draft a new PR description in `pr-body.md`. The tick posts it with no go, then starts the review of the new head. All of these must be true:

- The run pushed a head, and [its review](merge_by_tick.md#a-head-a-reply-run-pushed) is due. This takes low risk and a PR the tick could then merge.
- The PR changes no [key file](key_files.md), and nor does any other layer of its stack. Workshop can read the full list of files in each. Only you can merge a PR with a key file, and its description goes up in your name.
- `replies.json` is there and empty. It was already empty when the run ended. Emptying it later doesn't let the description out.
- Each finding has a fix or is a [declined note](#when-the-reply-run-stops-holding-the-merge). The comment is on the PR, and no fix or edit waits in the checkout.
- `pr-body.md` reads as it did when the run ended. It has text and is a plain file of 1 MB at most.
- Workshop finds no secret, email address or home path in the text. It first hides known kinds of token, which don't stop the post. The log gives the kind and leaves out the text. A path that starts with `~/` holds no user name, so it doesn't stop the post. Nor does a name with a version of two or three numbers, such as `ruff@0.17.6`. With four numbers it's an IP address, so it counts as an email address.
- Nobody changed the description after the run began. Lines that workshop adds for protected files or old faults don't count. Nor do line endings or blank space at the end.

Otherwise the new description waits for your go. A [second check](second_check.md) can add notes to the PR description after the run began. Those count as a change. Where a post fails, each tick tries again.

A review can be due while the run still waits. The event log then gets a `review_waits` line with the reason. It gets another line once the reason changes.

Until the comment is on the PR, that is the one reason in the line. After that, the line has each thing that waits. That is a reply, a finding that needs a fix or a fix not pushed.

The `sent_by` field of `pr_body_updated` is `tick` or `go`.

## Which fixes count

The agent writes `late-findings.json` in the run folder. A fix counts where this run pushed its commit to the PR. An older or made-up commit counts as no fix. A note that names one holds the merge. Where the file is missing or broken, the comment says it has no answer. Each finding then holds the merge.

## A refused comment

Workshop saves the comment before it sends it. Each later tick looks for its hidden mark on the PR. It sends the comment again only if the mark isn't there.

After 10 failed tries workshop tells you, and the run stays with you. Press `prefix+shift+u` in its workspace and give your go. Workshop then tries the comment again. Your go also [pushes and posts what waits](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr).
