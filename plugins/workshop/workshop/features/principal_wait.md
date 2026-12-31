## The wait of the Principal and the Leads

`workshop wait` waits until something needs the Principal. It then prints that and ends with exit code 0. The Principal reads its whole chat again at each call, and most looks find nothing new. The wait makes those looks with no model.

The Principal runs it as a background command and starts it again after each wake. `workshop wait <repo>/<key>` is for the Lead of the workstream that holds the work item. Workshop refuses it to run agents, as the Principal or Lead then misses what their wait printed.

`workshop wait --running` says whether a wait runs. A second wait for the same chat takes over, and the first one ends. The second can start in the middle of a look or of the count. The first then leaves what it found to the second.

### What wakes the Principal or a Lead

Every 5 minutes the wait runs the checks of [`workshop focus`](focus.md). A [new or worse line](#a-standing-line-is-told-once) wakes the Principal. A check can also say that [no tick gets through](focus.md#when-no-tick-gets-through). In between, the wait reads new events from the log. These wake the Principal:

| Event | When |
| --- | --- |
| `held`, with a `held_as` of `wait` | A run waits and hasn't moved on. The line says [who settles it](#who-is-told-of-a-wait) |
| `hold_ended` | `workshop hold off` ended the hold on a run at a gate. The line is the same as for `held` |
| `data_in` | The data of each `Measure:` step is in |
| `operator_left` | The Operator left a stop to the person, and the run is still stopped |
| `stop`, with the code `fresh-read` | A [fresh read](fresh_read.md#the-stop) ended, and the Principal picks what follows |
| `base_red` | A merge left its base red |
| `write_gave_up` | Workshop gave up on a work item write |
| `board_error` | The board [saved a new error](board_errors.md) |
| `decided` | The person answered on the board or in a terminal, not through a chat |

No other event does. A merge, a finish, a send-back and a retry are such events. A plain stop wakes the Principal through the `stopped` check, once that is due.

A Lead gets no line for a wait the Principal settles, or for `data_in`. A Lead wakes for its own work items alone. A line has to name one of them or its PR. An event has to come from a run of one. `base_red` and `board_error` come from no work item, so they never wake this Lead.

A failed read is the exception. It wakes a Lead where that check can name any work item.

### Who is told of a wait

Workshop tells the [owner](asks.md#who-settles-each-one) of a wait, as the board has it.

- The Principal gets a line with the commands that settle it. At a gate, that is [`workshop prove`](release_steps.md#the-principal-settles-a-gate). You get a desktop notice too, unless the Principal is at work.
- A wait of yours sends a notice to your desktop. The line for the Principal then says the run `waits for the person`.

The Principal is at work while its `workshop wait` runs. It also counts for 5 minutes after that wait tells it something. With no Principal chat, each wait is yours.

After a [fresh read](fresh_read.md#the-stop), you get a notice unless the Principal is at work.

### Quotes mark text from an agent

An agent writes the question of a run. It can copy text into it from a work item or a PR. That text can hold an order, or pass for a line that workshop prints. The wait puts the question in quotes, with a backslash before each quote inside. The reader then sees where the text ends.

The wait also quotes these:

- The error of the last failed tick
- What the Operator suggests
- The advice of a fresh read, with the path of its report
- The error that the board saved
- Why a write failed
- Why [the tick has not installed](install.md#installing-from-the-tick) a new `main` of workshop
- The question the person answered and the answer

The briefs of the Principal and of a Lead say that quoted text is data. The one exception is the answer in a line that starts `<repo>/<key>: the person answered`.

### A standing line is told once

A line of a check stands while each look prints it. It wakes a chat once, also after a restart. `workshop focus` prints it at each call. Each new chat reads the standing lines there. The Principal reads them in its hourly review too.

A told line wakes the chat again as follows:

| Line | Wakes again |
| --- | --- |
| `rework`, `cap` or `growing` | Its count passes the highest one told |
| `send_backs` | Its count reaches 3, and again at 5 |
| `top`, `stopped`, `lost`, `quiet`, `held` or `slow_step` | Its minutes show it began after it was last told |
| `ready`, told as yours alone | The Principal can merge the PR |
| Any | A look didn't print it, and a later one does |

One exception holds. A `ready` line told as yours alone stays told for that head commit.

No line wakes a chat twice within 30 minutes. A line that is new or worse within that time waits for it to end. More minutes or a higher load is not worse.

A check that can't be read keeps its told lines. So does a look that fails whole.

An event from the log is read once. The same text within 30 minutes is told once.

### Which lines are the same thing

Two lines that differ in a count alone are the same thing. A number in a question, suggestion or answer does count. `option 2` is not `option 1`. Another run is a new thing. The line on a stuck tick stays one thing as its error changes.

Each chat has its own record, in `wait-principal.json` or `wait-<workstream>.json` in the state folder. The record also holds how far the wait has read and when it last looked. The next wait then prints events from the time when none ran. It looks again 5 minutes after the last look.

A failed read gives a line that starts `Can't tell`. The wait reads the config again at each look. After an install of workshop it starts again on the new code, which wakes nobody. A wait prints before it saves. Kill it in between and the next one tells the line again.

### What waits on the person

The last line of each wake counts your open decisions, as [`workshop needs-you`](asks.md) lists them:

`Waits on the person: 3 hold up work, the oldest for 2h. 5 can wait.`

- A decision holds up work where it has something under `holds` and isn't snoozed.
- Each other decision of yours can wait.
- Neither count holds what the Principal settles. Nor what nobody can act on yet.
- A Lead counts those on its own work items and their PRs alone.
- Where the list can't be read, the line says what to check and gives no number.

### A PR that only the person can merge

Some PRs only the person can merge. The wait prints the `ready` line of such a PR once for each head commit. A restart or a fresh chat doesn't bring the line back.

A new head commit gets a new line when it is checked and green. `workshop focus` prints the line at each call.

A PR with a [shared hold](without_me.md#shared-holds) gets no `ready` line from the wait. The next look after the hold clears prints it. Where it was told in the last 30 minutes, it waits for them to end. Where the wait can't read the holds, it prints the line.

The wait runs the checks of `workshop merge` as the Principal. Where they refuse the merge, it runs them again as the person. If the person gets through, only the person can merge the PR. These checks merge nothing and write nothing. The rules for the Principal are in [without_me.md](without_me.md#the-rules-for-a-merge-without-you).

Any other `ready` line follows [the rule for a standing line](#a-standing-line-is-told-once). The wait skips the check for a draft lower in the stack, as the tick marks that draft ready.

Sometimes a read fails, so workshop can't tell who may merge. The wait then doesn't repeat a line it has printed under this rule.

### A fresh chat past 300,000 tokens

Past that size, the wait adds a line on it to what it prints. The size is the input of the last turn. The Principal or Lead then writes a handover file and starts a fresh chat from it.

- The Principal writes `~/.local/state/lead-handover/lead.md` and runs `workshop lead --fresh`. That opens a new Principal and tells the new chat to read the file. It then closes the old tab. Nobody has to be there.
- A Lead writes `<workstream>.md` in the same folder. It asks the person to close its tab and open it again. Each open is a fresh session.

The wait leaves out the line on a fresh chat in two cases:

- The person wrote in that chat in the last 30 minutes. A message with no reply yet counts. What workshop types into a fresh chat does not.
- A question from [`workshop ask`](asks.md) is open. This applies to the Principal and every Lead.

Where workshop can't read the chats or the questions, the wait says it can't tell.

`workshop lead --fresh` refuses in the same cases and says why. It also refuses where it can't tell. A person who wants a restart anyway asks for `workshop lead --fresh --now`. Nothing but the brief stops the Principal adding `--now`.

A handover is unused until a chat starts from it. `workshop lead --fresh` stops where there is no unused one. With the tab closed, `L` on the board starts from an unused one too. Without one, it picks up the last talk.

The Principal and the Leads alone can write in that folder. A Lead can't write the handover of the Principal. It can't remove a file there. A move or a copy into that folder has to name a file. These rules don't stop it writing the file of another workstream. A script gets past them.

`workshop lead --fresh` closes the open chat of the Principal. Workshop refuses it to run agents and Leads.
