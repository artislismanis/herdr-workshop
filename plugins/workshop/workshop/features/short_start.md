# A trial of a shorter start of the Principal chat

The brief, memory files and list of skills load again after each summary. This trial tests a shorter set of them. It is the second factor of [the trial of a lighter first-use hook](first_use_trial.md).

[Run an experiment](../../../../docs/how-to/run-an-experiment.md#a-shorter-start-of-the-principal-chat) says how to turn it on and read it.

## What loads again, and when

This is how Claude Code 2.1.358 loads each part.

| Part | When it loads | When it can change |
| --- | --- | --- |
| The brief, the rule files and the memory files | At each summary, `/clear` and new chat | At each of these |
| The list of skills | At each summary, `/clear` and new chat | At each of these |
| The skills of whole plugins | Only as a chat starts | At each new chat |

## The two versions

The versions take turns by stretch. A stretch is the part of a chat between two summaries. `today` has the brief, memory files and skill list you have with the trial off.

`shorter` differs in three ways:

- It leaves out each file in [`agents_skip_memory`](agents_skip_memory.md).
- It hides your skills and those of Claude Code, with `user-invocable-only` in `skillOverrides`. You can still type a hidden name.
- It moves parts of the brief that serve one job into skills.

`shorter` never hides `say-less:prose` or your `prose_skill`. Nor does it hide `use-workshop`, `workflow-authoring` or the skills below. Hiding `workflow-authoring` costs more tokens than hiding all the others saves.

Workshop learns skill names from `~/.claude/skills` and from chats of the Principal. It can't hide a skill it can't name.

## Plugin skills

Plugins take turns at each new chat the Principal tab opens. Every other one has each plugin of skills alone turned off. It never turns off a plugin with hooks, as a hook can be a guard. It keeps on a plugin with agents, commands or servers. It keeps on the plugin of your `prose_skill` too.

This turn is apart from `today` and `shorter`. A `today` stretch can run in a chat with plugins off.

With the trial on, the start hook leaves the plugin settings alone. A resumed chat keeps the plugins it had. A new chat you start by hand has the plugins of the chat before it.

## The skills of the brief

Workshop writes them to `.claude/skills` in the folder of the Principal. The short brief names each one with its job. `JOBS` in `short_start.py` lists the start of each line that moves.

| Skill | What moves | From |
| --- | --- | --- |
| `principal-open` | The steps as the chat opens | Drive delivery, Open the chat |
| `principal-steer` | A look at a run, how to steer it and how to fix a fault | Drive delivery, How to help |
| `principal-helpers` | How to start and watch a helper | Never build, Helper agents |
| `principal-fresh-chat` | How to start a fresh chat | Start a fresh chat |
| `principal-state` | Where the state and logs are | Where things are, How to help |
| `principal-cards` | How to show a decision | Decisions |
| `principal-evening` | The list for the night | Each evening |
| `principal-release` | The figures of `Measure:` steps | How to help |
| `principal-follow-ups` | How to bring follow-up work items | Follow-up work items |

A line that no job lists stays in the brief. Rules on merges, posts, denied commands, secrets and what needs your yes are never listed. A line that mixes such a rule with other text is not listed either.

Lead chats sit in folders inside that of the Principal. Their settings turn these skills off, with the trial on or off.

## Turns

Versions take turns as in [the first trial](first_use_trial.md#turns). A resumed chat keeps the version it had.

The start hook writes the brief, the skills and the local settings. It then waits 3 seconds, so that Claude Code loads the new files. It runs no program. It never opens, clears or restarts a chat.

A tab that opens a new chat gets the files before Claude starts.

The trial adds and takes out its own entries in `.claude/settings.local.json`. A turn keeps your entries. Opening the tab writes that file anew, as it does with the trial off.

Where that file is missing or isn't valid JSON, the trial says so. It leaves the file and starts the chat as `today`. The file `short-start.json` in the state folder holds the full brief and what the trial added.

## The event for a stretch

The `principal_stretch` event has a `version` field. It names both trials, such as `today+shorter`. A stretch with no second word ran with this trial off. `plugins_out` says whether plugin skills were out of that chat. Where `first_use_off` is true, the figures of the first trial leave the stretch out.

Workshop logs a stretch only where the chat loaded the brief of its turn. It reads this from the transcript, with the memory files and hidden skills. Where the load does not match, the next stretch takes the same turn.

## In `workshop stats`

`workshop stats` sets `today` and `shorter` side by side, in their own table. `--json` has them under `short_start_trial`.

## Turn it off

Take `short_start_trial` out of `[principal]`, or set it to `false`. Your full brief and settings come back at the next summary or new chat. Workshop then removes the skills of the trial.
