## Free slots

`workshop stats` lists the minutes each day, in UTC, with at least one slot free. Two free slots count once. It splits them in three:

- `empty`: the queue was empty.
- `blocked`: all waiting work items were blocked by other ones.
- `held`: a ready work item waited for some other reason. Under it are the three reasons that held one longest.

A tick looks at the slots once it has started what it can. It logs a `slots` event when the answer changes. The minutes are as exact as the time between ticks. A slot that frees and fills between two ticks counts as full.

The first held work item that isn't blocked gives the reason. A queue a tick can't read gives one too. At `max_open_prs`, saved links from GitHub and Jira say what is blocked.

A `held` event with a `blocked by` reason counts as `blocked`. A ready work item can have waited behind it.

The tick logs a limit on all work items by name: `usage limits`, `max_waiting` or `max_load`. With a limit on, it checks the saved queue for waiting work items.

With `max_waiting` alone, saved links can block all of them. The tick then reads `blocked`. With the other two, a blocked work item still counts as `held`.

A wait of over 30 minutes between two ticks is left out. The machine was asleep, or the timer was off. A day has no line if no slot stood free, or if it came before the first `slots` event.

The text lists the last 14 days that have a line. `--json` has them all under `free_slots`.
