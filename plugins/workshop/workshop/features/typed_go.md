## A go you type in the Principal chat

Type the action and the item in the Principal chat, and that is your go. A hook reads each message before the model does. It matches the fixed words below and saves the go. Then it gives the Principal the one command to run.

| You type | What it lets the Principal do |
| --- | --- |
| `queue 42` or `queue #12` | Queue that work item, whatever the `queue` list holds |
| `approve 42` or `approve #12` | Say yes at the gate, where `workshop approve` with no words would |
| `send back 42: <change>` or `send back #12: <change>` | Send the gate back with your change, which runs to the end of the message |
| `42 waiting on data` or `#12 waiting on data` | Pick that option of the gate, by [the rules for typed words](../../../../docs/reference/commands.md#how-typed-words-pick-an-option) |
| `merge 42` or `merge #12` | `merge 42` merges the PR of decision 42. `merge #12` merges PR 12, or the one open PR of work item 12. Both go by [the rules below](#a-merge-you-type) |
| `no 42`, `please don't merge #12` or `stop` | Nothing. [It takes back](#taking-a-go-back) unused goes, a click too |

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

One word of refusal or delay takes back unused goes, a click too. The words are `no`, `nope`, `not`, `dont`, `never`, `stop`, `wait`, `hold` and `cancel`. So are `pause`, `delay`, `later`, `until`, `skip`, `undo` and any word that ends in `n't`. The rest of the message decides which goes end:

| You type | What ends |
| --- | --- |
| `no 42`, `stop 42`, `no 42 and 43` or `no 5-7`, alone on a line | The goes on those decisions |
| `don't merge #12`, `my-app/12 is not ready` or `not` beside a link, with no other number | The goes on those work items or PRs |
| Any other no, such as `stop`, `don't merge 42` or `wait 5 minutes` | Every unused go |

The reply lists each go that ended. A go taken back by mistake costs you one more message.

Workshop ends those goes before it looks for used ones. Where that look fails, the goes in the table have ended all the same, and the reply gives the error. Where workshop can't delete one go, it still ends the others. The reply says which go can still count.

With no unused go, `wait 5 minutes` often gets no reply. It gets one where decision 5 waits at a gate. It gets one too where a go on its run, work item or PR was used.

- `no 42` ends a go given as `approve #12` too, where both are the same gate. It works after the decision got a new number. It ends the older goes on that gate too.
- Words in a marked paste don't count. Nor do words in the change after `send back`, in a link or in a name such as `my-app/no-cache`.
- An option of a gate can hold such a word, as in `#12 do not split it`. That still picks the option, where the message holds that option alone. `42 do not split it` picks it too, and ends every unused go first.
- A go that was used already stays used. The reply says so where you name its item or its decision.

### Who a no has to come from

A no counts only when you send it. A schedule, a task notice or another session can send the same words. Those end nothing.

The transcript doesn't have the message yet while the hook runs. The hook takes the goes back at once, and no command can use one. At the next command, message or tick, workshop reads who sent it:

- You did: the goes have ended, and the log gets its `taken back` line.
- A schedule, a task notice or another session did: the goes count again, unless [a newer one](#when-an-older-go-comes-back) takes their place.
- The transcript doesn't have it yet: the go can't be used yet. The Principal can run its command again in a minute.
- The transcript doesn't say who did: the goes have ended. A line can have no mark, or one workshop doesn't know. Claude Code can join it to another message. The transcript can also be missing or broken.

A go you type later still counts, whoever sent the no. Where the hook stops halfway through a no, workshop treats that no as one on every unused go.

### Which line goes with which message

You and a schedule can both send `stop`. Workshop has to know which line in the transcript is yours. A line counts for a message only where all four are true:

- The line has the same words as the message.
- The turn is the same, or the line has no turn. The hook gets the id of the turn, and the transcript has it too.
- A queued message joined the queue before the hook ran.
- No other message that can have these words still waits for its line. Claude Code can queue a message without its words. Workshop treats that one as if it had these words.

Until workshop finds that line, no command can use your go. The goes that a `stop` took back stay blocked too. Workshop drops a message with no line after a day. Each go it set aside ends then. You can type the go again.

A line with no turn can be of any message. Workshop then waits until each message with those words has one.

### When an older go comes back

You type `approve #1`. A schedule sends `wait with #1`, so workshop holds that go. You then type `send back #1: split it`.

Workshop later finds that no person sent the `wait`. It keeps your `approve` as the older go, and `send back` is the one that counts. Your `approve` counts again only if no person sent the `send back`.

Workshop numbers the goes on an item in the order they came. It doesn't sort them by time, as the clock can step back.

Before an older go comes back, workshop checks for a newer one. Where it can't tell, the older go ends:

- Workshop can't read a newer go on that item, or a part of it. You can have changed your mind there.
- A command is using a newer go, and workshop can't read that one.
- Workshop can't read its list of held goes, or a part of it. You can have said no there. Every unused go ends then.

A command can fail while workshop can't lock or save its goes. Its go ends then. Type the go again in each of these cases. The command or the reply says which go ended. The tick sends you a notice.

### A no in a change

A line of a change after `send back` can hold a word such as `not`, as in `port:80 not 443`. It stays part of the change.

A later line that is a go or a no alone is different, such as `approve 43`, `no 42` or `stop`. Workshop then saves nothing and ends no go. Send that line in a message of its own.

### Where workshop can't read or save its own files

The reply says which of these happened:

- Workshop can't read a saved go. It can be the go you named. Any no takes it back. Where workshop can't delete it, it can still count.
- Workshop can't list the saved goes. They stay, and each can still count.
- Workshop can't save its list of messages or lock its saved goes. A no then ends its goes, whoever sent it. Goes that an earlier message set aside can end with them.
- Workshop can't save a new go or click. The older one on that item ends too, in case you changed your mind.
- Workshop can't read the list of decisions or an entry in it. It then can't match `42` to a go. `no 42` ends every unused go.

### A `#` number has to fit one repo

A number such as `#12` fits a repo with an open work item, an open PR or a live run of that number. Where it fits two repos, workshop saves nothing and the reply gives their names. Type `queue my-app#12` or `queue my-app/12` then. It also saves nothing where it can't read one of your repos.

### How long a typed go lasts

- It counts once, within 24 hours.
- A new question, option, title, size or risk ends it. That holds for a merge that waits for its checks too. Type the go again, in the same turn if you like.
- A command that works ends its go and each older one on that item. One that fails puts its go back. One that dies halfway has used it, so type it again.
- A command uses the go it started with and no other. You can give a newer go on the same item before the command marks its own as used. The command then does nothing, and your newer go stays. After that mark, a newer go stops nothing.
- A newer click ends a go that a failed command put back. So does a newer go that another command used. Under a newer typed go, yours counts if no person sent that one.
- It counts for what it says alone. Changed hooks, a committed secret and an edit to a protected file still wait for the board or your terminal.

### A merge you type

`merge #12` stands in for the `merge` list of [the table](without_me.md) and for `merge` in `[operator] act`. It merges a high-risk PR, one with no rating and one that changes a [key file](key_files.md) or CI.

The number of a work item needs exactly one open PR. A run must have opened that PR. If not, its author must have a part in the repo, as anyone can write "closes #12". Where one of these fails, workshop saves nothing and says why. Type the number of the PR then, which works for any open PR.

The go lifts the rating and the key files alone. It can tighten a merge that already waits. The holds below then apply, even if you started that merge with `M`. Each of these stops it. Workshop looks when the command runs and again after the checks:

- A failed or missing check, or [a second check](second_check.md) that didn't pass.
- Requested changes, a missing approval, an open thread or a run that hasn't finished.
- An open decision that names the PR, or a `security` step passed by hand.

The go is for the PR you name. In a stack, each layer below needs its own go or has to pass the table. A waiting merge higher up can leave out your go for a lower layer. The command then fails and names that go. It still counts, so the Principal can run its command.

A new commit ends the go, a conflict fix by workshop too. An update that workshop made from the base doesn't, where its files are those of a clean merge. A new typed go lifts an earlier `workshop merge-cancel`. To end a merge that waits for its checks, use `merge-cancel`, as `no #12` takes back an unused go alone.

### A merge you type after an update from the base

The tick can bring the branch up to date before the Principal uses your go. A second check that said `safe` before then still counts, as your go does.

The command of the Principal saves your merge. The merge goes in by itself once the checks of the updated commit pass:

- An empty or short list of checks never counts as passed.
- Workshop marks a draft ready once those checks pass. The merge then waits for the checks this starts.
- No new second check starts while the merge waits.
- A failed check ends the merge. You get a notice.

### What proves you typed it

Claude Code marks each message in the transcript of the chat with who sent it. The command reads what came after the hook ran. It needs [the line of your message](#which-line-goes-with-which-message) there, with the mark of a person. A scheduled prompt, a task notice, a helper or another session has another mark or none. Where the proof is missing, the command refuses. For a queue or a gate, it says to open the question box. For a merge, type the go again or press `M`.

Claude Code puts tags round a paste of four lines or more. It does the same from about 800 letters. Workshop saves nothing from a message with those tags. A shorter paste has no mark, so it counts if every word of the message is part of a go.

A message you type while the Principal works counts too. Claude Code can join two waiting messages into one. The transcript then doesn't say who sent each part. A go in a joined message doesn't count. The reply asks you to type it again by itself.

A schedule can send the same words as your go. Your go still counts. Another session can send the same words while yours wait in the queue. Workshop then can't tell them apart, so type the go again.

The Principal is refused writes to the saved go and to the transcript. It is refused `workshop typed-go` too, which is the command of the hook. [Limits of the guard](without_me.md#limits-of-the-guard) says what gets past that.

### Which chats have it

The Principal chat alone has the hook. A chat keeps the hooks it opened with. After an update, open a fresh one with `workshop lead --fresh`. Your other sessions need [a click](without_me.md#settling-a-gate-on-your-click). `start`, `retry`, `override`, `drop` and `decide` take no typed go.

### The log of each go

Workshop writes a `go_ended` line to `events.jsonl` for each go it used or took back. For a no, it does so once it knows that [the no counts](#who-a-no-has-to-come-from). The line has the command, your words and `typed` or `click`. Workshop hides tokens in your words, and the line stays on this machine. At a gate, `typed` is also the source in [the decision log](audit.md#who-gave-the-answer) and in `answers.jsonl`. This counts the goes by source:

```bash
jq -rs 'map(select(.type == "go_ended")) | group_by([.how, .source]) | .[] | "\(.[0].how) \(.[0].source) \(length)"' ~/.local/state/workshop/events.jsonl
```
