## A go you type in the Principal chat

Type the action and the item in the Principal chat, and that is your go. A hook reads each message before the model does. It matches the fixed words below and saves the go. Then it gives the Principal the one command to run.

| You type | What it lets the Principal do |
| --- | --- |
| `queue 42` or `queue #12` | Queue that work item, whatever the `queue` list holds |
| `approve 42` or `approve #12` | Say yes at the gate, where `workshop approve` with no words would |
| `send back 42: <change>` or `send back #12: <change>` | Send the gate back with your change, which runs to the end of the message |
| `42 waiting on data` or `#12 waiting on data` | Pick that option of the gate, by [the rules for typed words](../../../../docs/reference/commands.md#how-typed-words-pick-an-option) |
| `merge 42` or `merge #12` | `merge 42` merges the PR of decision 42. `merge #12` merges PR 12, or the one open PR of work item 12. Both go by [the rules below](#a-merge-you-type) |
| `no 42`, `please don't merge #12` or `stop` | Nothing. [It ends](#taking-a-go-back) unused goes, a click too |

Here `42` is a decision and `#12` is a work item or a PR. [What each number means](#what-each-number-means) has the rest.

- Capitals don't matter. `yes`, `ok`, `please` and `thanks` can stand before a go on the same line. They can follow `queue`, `approve` or `merge` too.
- One message can hold several goes. Put each on its own line. `queue`, `approve` and `merge` can share one, with a comma or `and` between them.
- Workshop saves all the goes of a message or none. Each line that isn't blank has to be a go that counts. [Each line has to count](#each-line-has-to-count) has the forms that fail.
- `yes` alone, a question and `merge #12 once CI is green` save nothing.
- The hook never stops or changes your message. It calls GitHub only where the message holds a go.

### What each number means

| Number | What it stands for |
| --- | --- |
| `42` | An open decision. The board, `workshop needs-you`, `workshop page` and the question box all give it |
| `#12`, `my-app#12` or `my-app/12` | A work item or a PR, and never a decision |
| `1.` in front of an option | That option, on that card alone. `workshop decide 42 1` picks it |
| The number of a follow-up | A drafted work item, for [`workshop follow-ups`](asks.md) alone |
| `1st` on the Backlog | The place of a work item in the queue. No command takes it |
| The number of a line on `workshop page` | The place of that line on the page. No command takes it |

### A decision number has to be current

A bare number stands for the decision as it read when it got that number. [A change gives it a new one](asks.md#when-a-number-changes). Workshop saves no go in these cases, and the reply says why:

- No open decision has the number. The reply says what it stood for, where workshop still knows. Where the decision changed, the reply gives its new number and title.
- The decision is of another kind, such as `merge 42` for a gate. The reply says which words fit, or that no typed go does.
- [The work item or PR is newer than the list](#where-the-work-item-or-pr-is-newer-than-the-list).
- Workshop gave the number out while it read your message. You can't have seen it on this decision.
- Workshop can't read the list, or an older version saved that decision. Type the go with `#` then, such as `approve #12` or `merge #12`.

### Where the work item or PR is newer than the list

The list goes by saved files. Before workshop saves a go by number, it checks these at their source:

- For a merge, the commit and the title. The next tick or `workshop refresh` reads the PR again. The decision then gets a new number.
- For a question on the queue, the title, size and risk.
- For a gate, the title. Workshop checks the risk too, where the list has one. A risk that workshop can't read counts as new. An item with no rating keeps the risk on the list.

No tick reads the last two again. Workshop goes on refusing their number. The reply says what changed and gives a form that works, such as `approve my-app/12`. Read the change, then type that.

Where the list has no risk for a gate, workshop saves the go. The reply gives the risk.

### Each line has to count

One line that is no go stops every go in the message. The reply says so where another line is one. `merge #12` with `#13 has to go in first` under it merges nothing. Workshop checks each line before it saves anything. Type the goes again in a message of their own. Each of these stops them all:

- Other words, on any line and about any item. A line of `yes` or `thanks` alone counts as other words.
- An option that the gate doesn't have, or an item with no gate.
- An item that workshop can't find, or one that is closed.
- Two goes for one gate, such as `approve #12` with `send back #12: split it`.
- A go with [a word of refusal or delay](#taking-a-go-back) beside it.

A change after `send back` runs to the end. Over several lines, it can have no other go above it or in it.

Plain talk gets no reply, such as `#12 is broken` with no gate on 12. Nor does `3 runs look stuck` with no gate on decision 3.

### Taking a go back

One word of refusal or delay ends unused goes, a click too. When the command for a go runs, workshop looks for such a word. If it finds one, it refuses with `the person said no after it`. The words are `no`, `nope`, `not`, `dont`, `never`, `stop`, `wait`, `hold` and `cancel`. So are `pause`, `delay`, `later`, `until`, `skip`, `undo` and any word that ends in `n't`. The rest of the message decides which goes end:

| You type | What ends |
| --- | --- |
| `no 42`, `stop 42`, `no 42 and 43` or `no 5-7`, alone on a line | The goes on those decisions |
| `don't merge #12`, `my-app/12 is not ready` or `not` beside a link, with no other number | The goes on those work items or PRs |
| Any other no, such as `stop`, `don't merge 42` or `wait 5 minutes` | Every unused go |

The hook ends no go and gives no reply to a no. A go ended by mistake costs you one more message.

- `no 42` ends a go given as `approve #12` too, where both are the same gate. It works after the decision got a new number.
- Words in a marked paste don't count. Nor do words in the change after `send back`, in a link or in a name such as `my-app/no-cache`.
- The message that gave a go never ends that go, as in `#12 send back: do not split it`. With the number of a decision first, as in `42 send back: do not split it`, it ends every other unused go.
- Your go also stays where the same go comes alone in another form. At a gate with one question, `#12 send back: do not split it` is the same go as `send back #12: do not split it`. A click on an option is the same go as its label, typed after `#12`.
- An option of a gate can hold such a word, as in `#12 do not split it`. That still picks the option, where the message holds that option alone. `42 do not split it` picks it too, and ends every other unused go.
- A go that was used already stays used. For a merge that waits, see [a merge you type](#a-merge-you-type).
- A new go after a no counts once workshop saves it, in the same turn too. Until then the old go stays ended, even if you type the same words.
- A command can fail before you say no. Workshop then refuses the go of that command.
- Workshop has to read the list of decisions to match `42` to a go. Where it can't, `no 42` ends every unused go. Workshop repairs a broken list when it next saves the list. That can lose what `42` stood for. It first takes back each go that has a no after it.

### Who can end a go

A command reads the transcript of the chat where you gave the go. It reads each message after the go. Claude Code marks who sent most of them. A schedule, a task notice, another agent or a summary of the chat ends no go. That holds whatever its words. A no in your own message ends a go. So does a no in a message with no mark, as it can be yours.

A message from a teammate agent has no mark, but it ends no go. Claude Code puts fixed words round it, and workshop looks for those. With any other line before or after them, the whole message counts as yours.

- A no counts in the chat of the go alone. A no in another chat ends nothing.
- A no that still waits in the queue of Claude Code isn't in the transcript yet. A command that runs then doesn't see it.
- A no typed before a go can reach the transcript after workshop saved that go. It then ends the go.
- A message from a machine can read as your go, in any form. Your go then stays. The machine can ask for something else on that item instead. That replaces your go. No command runs on the new one, so type your go again.

### A no in a change

A line of a change after `send back` can hold a word such as `not`, as in `port:80 not 443`. It stays part of the change.

A later line that is a go or a no alone is different, such as `approve 43`, `no 42` or `stop`. Workshop then saves nothing. A no on that line ends no go either. Send that line in a message of its own.

### A `#` number has to fit one repo

A number such as `#12` fits a repo with an open work item, an open PR or a live run of that number. Where it fits two repos, workshop saves nothing and the reply gives their names. Type `queue my-app#12` or `queue my-app/12` then. It also saves nothing where it can't read one of your repos.

### How long a typed go lasts

- It counts once, within 24 hours. It counts again only where its command failed.
- It counts in the chat you typed it in, and in a Claude process that chat started. A fresh chat or one after `/clear` needs a new go.
- A new question, option, title, size or risk ends it. That holds for a merge that waits for its checks too. Type the go again, in the same turn if you like.
- A command that dies halfway has used its go. Type it again.
- It counts for what it says alone. Changed hooks, a committed secret and an edit to a protected file still wait for the board or your terminal.

### A merge you type

`merge #12` stands in for the `merge` list of [the table](without_me.md) and for `merge` in `[operator] act`. It merges a high-risk PR, one with no rating and one that changes a [key file](key_files.md) or CI.

The number of a work item needs exactly one open PR. A run must have opened that PR. If not, its author must have a part in the repo, as anyone can write "closes #12". Where one of these fails, workshop saves nothing and says why. Type the number of the PR then. That works for any open PR, one from Dependabot too.

Take a PR that no run opened, whose author has no part in the repo. The work items it says it closes count for nothing. Your go merges it even with an open decision about one of them. A decision that names the PR still stops it.

Where that author has a part, those work items count. With any decision open, workshop has to read them all. It can't read one in another repo, or more than 50. The merge then waits for `M`.

The go lifts the rating and the key files alone. It can tighten a merge that already waits. The holds below then apply, even if you started that merge with `M`. Each of these stops it. Workshop looks when the command runs and again after the checks:

- A failed or missing check, or [a second check](second_check.md) that didn't pass.
- Requested changes, a missing approval, an open thread or a run that hasn't finished.
- An open decision that names the PR, or a `security` step passed by hand.

The go is for the PR you name. In a stack, each layer below needs its own go or has to pass the table. A waiting merge higher up can leave out your go for a lower layer. The command then fails and names that go. It still counts, so the Principal can run its command.

A new commit ends the go, a conflict fix by workshop too. An update that workshop made from the base doesn't, where its files are those of a clean merge. A new typed go lifts an earlier `workshop merge-cancel`. To end a merge that waits for its checks, use `workshop merge-cancel <url>`, as `no #12` ends an unused go alone.

### An update from the base after you type a merge

The tick can bring the branch up to date before the Principal uses your go. After a clean update, a second check that said `safe` before it still counts.

The first command of the Principal then merges nothing, even where all checks have passed. It saves your merge, which waits at least 90 seconds. A second command in that time changes nothing. The merge goes in by itself once the checks of the updated commit pass:

- Each required check has to show on the updated commit. No checks at all never counts as a pass.
- Workshop marks a draft ready once those checks pass. The merge then waits for the checks this starts. Where you mark the draft ready yourself, the merge waits for each required check.
- No new second check starts while the merge waits.

Where a hold above applies, such as an open thread, workshop refuses that first command. It does the same where git can't compare the files of the update. It keeps your go and saves no merge, so the Principal can try again.

A go you type after the update needs no such wait. Where the PR takes a second check, that check has to count for the updated commit.

Only the PR you name keeps its `safe`. A lower PR in its stack needs a second check of its own new commit.

### What ends a merge that waits after an update

You get a notice for each of these:

- A check fails, or anyone else pushes a commit.
- The PR goes back to draft after it was ready, whoever put it there. Workshop does that itself where GitHub fails right after the PR left draft.
- A second check says `not safe` of the checked commit or a later update. One on the commit of your go counts too, where the last check read the updated commit.
- No check from before the update is back an hour after the first command. An update can rename a check.

After that hour, type the go again. Where a second check is due, wait for its `safe` first. If the run of the PR is gone, press `M`. A go you type after a return to draft counts, for the same commit too.

### What proves you typed it

Claude Code marks each message in the transcript of the chat with who sent it. The command reads what came after the hook ran. It needs the same words there, in a message with the mark of a person. A scheduled prompt, a task notice, a helper or another session has another mark or none. Where the proof is missing, the command refuses. For a queue or a gate, it says to open the question box. For a merge, type the go again or press `M`.

Claude Code puts tags round a paste of four lines or more. It does the same from about 800 letters. Workshop saves nothing from a message with those tags. A shorter paste has no mark, so it counts if every word of the message is part of a go.

A message you type while the Principal works counts too. Claude Code can join two waiting messages into one. The transcript then doesn't say who sent each part. A go in a joined message doesn't count. The reply asks you to type it again by itself.

The Principal is refused writes to the saved go and to the transcript. It is refused `workshop typed-go` too, which is the command of the hook. [Limits of the guard](without_me.md#limits-of-the-guard) says what gets past that.

### Which chats have it

The Principal chat alone has the hook. A chat keeps the hooks it opened with. After an update, open a fresh one with `workshop lead --fresh`. Your other sessions need [a click](without_me.md#settling-a-gate-on-your-click). `start`, `retry`, `override`, `drop` and `decide` take no typed go.

### The log of each go

Workshop writes a `go_ended` line to `events.jsonl` for each go it used. It writes one too where a question box or `merge-cancel` took a go back. A no in the chat writes a line in one case alone. That is where workshop then [repairs the list of decisions](#taking-a-go-back). Each line has the command, your words and `typed` or `click`. Workshop hides tokens in your words, and the line stays on this machine. At a gate, `typed` is also the source in [the decision log](audit.md#who-gave-the-answer) and in `answers.jsonl`. This counts the goes by source:

```bash
jq -rs 'map(select(.type == "go_ended")) | group_by([.how, .source]) | .[] | "\(.[0].how) \(.[0].source) \(length)"' ~/.local/state/workshop/events.jsonl
```
