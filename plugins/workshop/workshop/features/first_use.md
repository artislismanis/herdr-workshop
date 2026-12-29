# The first use of a command

A hook in the Principal chat stops the first use of each command that acts. It gives the text of `workshop <command> --help` and says where the run is and why. The call hasn't run. It is no denial. The Principal reads the text. If the call still fits, it sends the same call again and that one passes.

[A trial](first_use_trial.md) can swap in a lighter hook, which lets most first uses run.

## What it stops

The hook stops each command that workshop refuses to a run agent, plus `follow-up`. The hook counts uses by the name of the command. The text of `note` covers `note --stop` too. It stops two new commands in one call once, with both texts.

These pass:

- A command that only reads, such as `status` or `explain`.
- A form that only reads, such as `workshop decisions` with no other word.
- `workshop wait`, and `workshop page` with no other word.
- Any command with `--help`.
- Text that only names a command, such as a search for it.

The hook can't read some calls, such as one with an open quote. It stops one of those once where it names such a command. Every older check of the hook comes first. A call that one of them stops doesn't count as a use.

`decide` sends another command, such as `send-to`. The hook gives only the text of `decide`. That text says to read `--help` of the other command first.

## Which run the state is for

The hook looks for the run or PR in the call. `workshop decide <number>` and `workshop ask drop <number>` have only a number. The hook looks that up in [the list of open decisions](asks.md). For a question from the Principal, it gives the state of each run on the `Holds up:` line. Runs that wait on those are left out.

`workshop reconcile` takes the number of a proposed note, after `apply` or `skip`. The hook gives the state of the run on the work item of that note.

`workshop finish` goes by the folder it runs in, after any `cd` in the call. The hook does the same. It gives the state of each run in that worktree, save those that ended. An ended review counts, as `finish` can post it.

## Calls with an unknown state

The hook says the state is unknown where it finds no run:

- A command that touches no run, such as `workshop update`.
- A decision on a follow-up or on a PR with no run.
- A work item with no run, in the call or in a proposed note.
- A number that isn't in the list of open decisions or of proposed notes.
- `workshop finish` in a folder that isn't the worktree of a run. The hook can't tell the folder in a loop, or with an option such as `env -C`.

## When it asks again

Each text comes once in a chat. After a summary of the chat or a `/clear`, each comes once more. A resumed chat keeps what it was shown. An `Agent` helper has its own record, so it gets each text at its own first use.

The record is an empty file for each command, in `agent-settings/first-use/<session>` in the state folder. Where the hook can't keep it, the call passes. That goes for a chat with no session id, a folder it can't write to and [old state that waits for a move](../../../../docs/reference/run-files.md#the-format-number-of-a-run).

## What it never does

The hook starts no program and takes no lock. It changes no run, event, note or work item, and a click that waits for `approve` stays unused. Where it can't read the run, it says the state is unknown and still gives the text. Run agents, talks and Leads don't have this hook.
