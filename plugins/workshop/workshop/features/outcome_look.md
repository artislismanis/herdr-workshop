# The look at merged PRs

`workshop outcome-look` finds out [what became of merged PRs](../../../../docs/reference/cost-and-trust.md#cost). Its reads are slow, so it runs as a process of its own. They hold up no merge, start or install.

The tick starts it when a look is due, and you never need to type it. It reads with no lock, then takes the lock to log what it found. None starts during the hourly limit of GitHub.

A look can fail to save, where the lock stays busy or an install lands meanwhile. A later tick then makes it again. A read that hangs is ended when the next look is due. A killed look logs nothing.

A run agent can't start this command.
