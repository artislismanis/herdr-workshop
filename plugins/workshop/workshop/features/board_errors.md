## Errors of the board

The board saves its errors in `~/.local/state/workshop/board-errors.json`. It saves a failed read, a broken command and any error that ends it.

It also saves a start of `workshop board` that fails. `q`, `ctrl+c` and a closed pane are not errors. A command that stops with its own message is not saved.

### Each error in the file

Each error has its message and trace. It also says when it was first and last seen. It has a count and the commit of the code.

Two errors are the same when their type and place in the code match. Their messages can differ. A failed start with no trace is matched on its message.

The board hides common kinds of token. It hides your own tokens from the config and environment too. The file stays under 64,000 bytes.

The error seen longest ago goes first. It counts as new if it comes back. The board saves nothing while a [saved file has an old format](../../../../docs/reference/run-files.md).

Where a save fails, the board carries on without it. Two open boards can save at once, so a count can be short.

### After an install

You can install while the board is open. The open board then fails to load some new files. It stays open and saves that error.

It still logs [its times](board_timing.md) each hour. Quit and open it again to run the new code.

### Who hears of it

- A new error adds a `board_error` line to the event log. It gives the path of `board-errors.json`.
- [`workshop wait`](principal_wait.md#what-wakes-the-principal-or-a-lead) passes that line to the Principal.
- After an error ends the board, it says so once when you next open it.
