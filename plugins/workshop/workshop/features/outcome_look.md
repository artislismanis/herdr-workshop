# The look at merged PRs

`workshop outcome-look` finds out [what became of merged PRs](../../../../docs/reference/cost-and-trust.md#cost). Its reads are slow, so it runs as a process of its own. It holds up no merge, start or install.

The tick starts it when a look is due. You never need to type it. A run agent can't start this command.

It reads with no lock, then takes the lock to log its findings. No new read starts during the hourly limit of GitHub.

## A query to GitHub reads up to 50 items

A merged PR is one item. Its work item is another where it is on GitHub. Each further 100 links need one more item in a later query. Jira and other sources read their own work items.

## A look is due every 6 hours

- An install lands during the look. The look keeps its findings in `outcome-look.json`. The next tick logs them and reads nothing on GitHub.
- The look fails to save for another reason, such as a busy lock. It is due again an hour later.
- The look meets the hourly limit. It stops reading, then logs its findings and one `check_failed`.
- A read hangs. Workshop ends the look when the next is due, and it logs nothing.
