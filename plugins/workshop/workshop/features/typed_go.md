## A go you type in the Principal chat

Type the action and the item in the Principal chat, and that is your go. A hook reads each message before the model does. It matches the fixed words below and saves the go. Then it gives the Principal the one command to run.

| You type | What it lets the Principal do |
| --- | --- |
| `queue #12` | Queue that work item, whatever the `queue` list holds |
| `approve #12` | Say yes at the gate, where `workshop approve` with no words would |
| `send back #12: <change>` | Send the gate back with your change, which runs to the end of the message |
| `#12 waiting on data` | Pick that option of the gate, by [the rules for typed words](../../../../docs/reference/commands.md#how-typed-words-pick-an-option) |
| `merge #12` | Merge PR 12, or the one open PR of work item 12, by [the rules below](#a-merge-you-type) |
| `no #12`, `not now #12` or `don't merge #12` | Nothing. It takes back each unused go for that item, a click too |

- Capitals don't matter. `yes`, `ok`, `please` and `thanks` can stand beside a go.
- One message can hold several goes. Put each on its own line, or put a comma or `and` between them.
- A message with any other words saves nothing. That takes in a question, a bare `yes`, a number such as `3` and `merge #12 once CI is green`.
- Two goes for one item in one message save nothing. Nor does a message with both a go and a `no`.
- The hook never stops or changes your message. It calls GitHub only where the message holds a go.

### A number has to fit one repo

A bare number fits a repo with an open work item, an open PR or a live run of that number. Where it fits two repos, workshop saves nothing and the reply gives their names. Type `queue my-app#12` or `queue my-app/12` then. It also saves nothing where it can't read one of your repos.

### How long a typed go lasts

- It counts once, within 24 hours. It counts again only where its command failed.
- A new question, option, title, size or risk ends it.
- A command that dies halfway has used its go. Type it again.
- It counts for what it says alone. Changed hooks, a committed secret and an edit to a protected file still wait for the board or your terminal.

### A merge you type

`merge #12` stands in for the `merge` list of [the table](without_me.md) and for `merge` in `[operator] act`. It merges a high-risk PR, one with no rating and one that changes a [key file](key_files.md) or CI. A number that is a work item needs exactly one open PR. Otherwise workshop saves nothing and says why.

These still stop the merge. Workshop looks when the command runs and again after the checks:

- A failed or missing check, or [a second check](second_check.md) that didn't pass.
- Requested changes, a missing approval, an open thread or a run that hasn't finished.
- An open decision that names the PR, or a `security` step passed by hand.

The go is for the PR you name. In a stack, each layer below needs its own go or has to pass the table.

A new commit ends the go, a conflict fix by workshop too. An update that workshop made from the base doesn't, where its files are those of a clean merge. A new typed go lifts an earlier `workshop merge-cancel`. To end a merge that waits for its checks, use `merge-cancel`, as `no #12` takes back an unused go alone.

### What proves you typed it

Claude Code marks each message in the transcript of the chat with who sent it. The command reads what came after the hook ran. It needs the same words there, in a message with the mark of a person. A scheduled prompt, a task notice, a helper or another session has another mark or none. Where the proof is missing, the command refuses. For a queue or a gate, it says to open the question box. For a merge, type the go again or press `M`.

Claude Code puts tags round a paste of four lines or more. It does the same from about 800 letters. Workshop saves nothing from a message with those tags. A shorter paste has no mark, so it counts if every word of the message is part of a go.

A message you send while the Principal works counts too. Claude Code can join two that wait into one. The go counts if each other part is a go or a message that waited.

The Principal is refused writes to the saved go and to the transcript. It is refused `workshop typed-go` too, which is the command of the hook. [Limits of the guard](without_me.md#limits-of-the-guard) says what gets past that.

### Which chats have it

The Principal chat alone has the hook. A chat keeps the hooks it opened with. After an update, open a fresh one with `workshop lead --fresh`. Your other sessions need [a click](without_me.md#settling-a-gate-on-your-click). `start`, `retry`, `override`, `drop` and `decide` take no typed go.

### The log of each go

Workshop writes a `go_ended` line to `events.jsonl` for each go it used or took back. The line has the command, your words and `typed` or `click`. Workshop hides tokens in your words, and the line stays on this machine. At a gate, `typed` is also the source in [the decision log](audit.md#who-gave-the-answer) and in `answers.jsonl`. This counts the goes by source:

```bash
jq -rs 'map(select(.type == "go_ended")) | group_by([.how, .source]) | .[] | "\(.[0].how) \(.[0].source) \(length)"' ~/.local/state/workshop/events.jsonl
```
