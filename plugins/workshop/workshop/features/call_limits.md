# A time limit on each call

A tick holds the lock while it calls `git`, `gh`, `wt` and others. Most go through `shell.run`, which gives each call a limit. At the limit, workshop kills the command and all it started.

## The limits

A call through `shell.run` that names no limit gets 10 minutes. These get longer, or none:

| Call | Limit | Why |
| --- | --- | --- |
| `wt switch` and `wt remove` | 30 minutes | A hook can install packages |
| `git push`, plain or with a lease | 30 minutes | A hook of the repo can run its tests |
| `ci` and `ci_status` from the config | 30 minutes | The command is yours and can do anything |
| A `workshop` command from the board | none | It waits for the lock, then acts. A kill would stop a push halfway |
| `xdg-open` | none | It can run as long as your browser. A kill would close the browser |

The error names the command and the limit. Workshop does not run it again. The post or the push can already be on GitHub.

A killed `git` can leave a lock file, such as `index.lock`. The next `git` call then fails and names the file. A program that moves to a session of its own is not killed.

A command with a limit has no terminal. So `git push` fails where you have to type the passphrase of a key.

`workshop doctor` gives some `gh` and `git` calls 60 seconds. These have no terminal either, and the limit kills all they started. A Ctrl-C sent to `doctor` ends them at once. A `SIGTERM` or a closed terminal can end `doctor` and miss these calls. They then run on with no limit.

## The log gets each slow call

A call that takes over half its limit logs a `slow_call` line. The line holds the first two words of the command at most. It also holds the seconds, the limit and whether the limit ended the call.

Some commands keep no log, such as `workshop doctor` and `workshop update`. They print the line to stderr. A command that can't save the line does the same, and adds the reason.

## A tick ends after 90 minutes

`workshop-tick.service` has `TimeoutStartSec=90min`, for a tick that waits on anything else. At that point systemd sends the tick a `SIGTERM`. The tick kills each `shell.run` call it waits on that has a limit. Then it ends, and the next tick gets the lock.

The commands of steps keep running, as the unit has `KillMode=process`. Other programs keep running too, such as a call to a model. A tick you run by hand has no limit of its own.
