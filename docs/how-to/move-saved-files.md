---
type: How-to
title: "Move the saved files to format 3"
description: "Move the saved files and the config to the names of format 3, once on each machine, and how to undo it."
tags: ["runs", "files", "update"]
status: draft
---
## When to do it

Workshop reads saved files in format 3 alone. `workshop doctor` fails on older ones and prints the command to list the move.

Until you move them, each install goes back to the version from before. Your runs go on under that version, and no saved file changes.

## Move the files

Do this once on each machine, in one sitting. `<checkout>` is the clone that `workshop` is installed from.

1. Settle the merge offer of each second AI review. The move changes the time on its report, so workshop would refuse the offer.
2. Run `workshop schedule off` and `systemctl --user stop workshop-sample.timer`. Wait until `systemctl --user is-active workshop-tick.service` says `inactive`.
3. Ask the Principal and each Lead to [write a handover](../reference/run-files.md#the-chat-of-the-principal-in-a-move). Then close the board, the Principal, each Lead and each agent, idle ones too.
4. Run the command below. It copies the new script beside your checkout, lists each change and writes no saved file.
5. Make each change it lists as `Change by hand`. Look for old step names in each `workflow.md` and prompt of your own too, as the script reads no plain text.
6. Run the last line again. Go on once it says `the lock on --apply is off`, and prints neither `Stop these` nor `Change by hand`.
7. Run the last line with `--apply` added: `python3 ~/.cache/workshop-move/main/scripts/move_state.py --checkout <checkout> --apply`. After a cut-off, run it again.
8. Run `git -C <checkout> merge --ff-only origin/main`.
9. Run `workshop update`, which installs the new version. If that says `Went back to`, fix what it names and run steps 8 and 9 again.
10. Run `workshop schedule 5min` and `systemctl --user start workshop-sample.timer`.

```bash
git -C <checkout> fetch origin main
mkdir -p ~/.cache/workshop-move/main
git -C <checkout> archive origin/main scripts plugins/workshop/workshop/store.py | tar -x -C ~/.cache/workshop-move/main
python3 ~/.cache/workshop-move/main/scripts/move_state.py --checkout <checkout>
```

The version from before refuses the moved files. Between steps 7 and 9 no `workshop` command works on a run.

## Undo the move

The undo needs the old version of workshop and the old config too, as each version reads its own names alone.

1. Run `workshop schedule off` and close all agents, as in steps 2 and 3 above.
2. Run the script with `--undo <backup>`, the folder that the move printed. It lists what it would put back, save and remove.
3. Run it again with `--apply` added. After a cut-off, run the same command again.
4. Put the old version and the old config back by hand, before workshop starts.
5. Run `workshop schedule 5min` and start the other timer, as in step 10 above.

Never start workshop on half an undo. [What you lose in an undo](../reference/run-files.md#what-you-lose-in-an-undo) says what came after the move and where it goes.
