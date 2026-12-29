## Hide tokens

Claude Code runs `workshop hide-tokens` after each tool call of an agent. This hook swaps each token for `<hidden secret>` and keeps the rest of the result. It prints nothing where it finds no token. [Safety](../../../../docs/reference/safety.md#tokens-in-what-a-tool-prints) lists the output it can't clean. It runs on every call, so `bin/workshop` loads it without the rest of workshop. Import nothing heavy at the top of the file.

The token types are in `SHAPES` in [`leaks.py`](../leaks.py). The [commit scan](../../../../docs/reference/safety.md#safety) reads the same list. The hook also finds a token stuck to other text. It hides a private key from its header to its footer. Where the footer is missing, the next 16,000 characters go.

A random value set on a name such as `password` goes too. The hook leaves a UUID set on such a name. The hook also leaves an unquoted name in code, such as `self.tools.agent_token`. Punctuation after that name or after a UUID changes nothing. Both go where a random value of 16 characters or more follows the punctuation. The value of a name that ends in `_id` or `_hash` stays as well. Any other secret gets through. A secret split over two results does too. An agent that copies hidden text into a file writes `<hidden secret>` there.

### A failed hook shows on the run

Claude Code notes in the transcript where the hook breaks or runs out of time. It does the same where the hook finds a token in a failed call. The next tick reads that note, logs `output_unhidden` on the run and notifies you. `workshop explain` lists the event. A hook of your own that times out after a tool call counts too. The note doesn't say whose hook it was. The Principal has no run, and nor has a talk in your main checkout. There the error shows in the pane alone.

A new agent runs the hook as `~/.local/bin/workshop hide-tokens`. Its hooks stay the same through an update of workshop. One from an older copy can run it as `workshop hide-tokens`. The tick and `workshop doctor` match both.
