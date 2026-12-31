# Breaking the code to test the tests

On a high-risk run, a script can make breaks in the changed code. It makes one at a time, then runs the tests of the broken line. A break that no test notices shows a weak test. The script calls no model. `ai-review` and `security` read its report.

The script is off by default. Set [`break_minutes`](#the-time-limit) above `0` to turn it on for a repo. While it is off, no review waits for it or gets its report.

It starts as `qa` starts, once for each state of the files. The first review waits for it. The report is `breaks.md` in the [run folder](../../../../docs/reference/run-files.md#run-files).

## The breaks

- The script takes a check out. An `if` never passes, a `raise` goes or a call on its own line goes.
- It loosens a condition. It drops a part of an `and` or `or`, moves a limit or flips `return True`.
- It makes a function do nothing.
- It takes a row out of a data file that Python tests read.

It breaks Python code and data files. For other code, such as shell, the report says "not tried". It leaves tests, docs and prompts alone. A changed Python statement that no test runs counts as not noticed. A changed line of any other shape, such as a constant, gets no break.

## What it runs

The script runs the test files whose names or imports match the changed code. A file with more breaks gets more of them. Any other changed test file comes last. It runs up to 100 in all, and the report lists each one. Any other test file counts for nothing.

First it records which tests run which lines, in child processes too. Then it runs those tests on each break. A test that fails with nothing broken never counts.

The tests of a break get three times their normal time plus ten seconds. A break can make them hang, or a slow fixture can take that long. Two more runs tell which. They use the same copy, as a fixture can be quick on another:

- The first is on unbroken code. If its tests don't pass in time, the break counts as not tried.
- The second has the break again. If it runs out of time too, the break counts as noticed. If it ends in time, its own result counts.

For Python test files, the commands come from the `touched` table of the repo. Where that names none, the script uses `python3 -m pytest`. A repo with no Python test file gets a report with nothing tried.

## The time limit

The test runs take cores from the [pool of `workshop suite`](../../../../docs/reference/commands.md). A waiting `qa` gets its own first. Lines with the fewest tests go first. At the limit, the report lists the rest as not tried.

```toml
[repos.shop]
break_minutes = 15   # default: 0, which is off
```

On a large change, the limit can leave most changed lines not tried. The reviews then judge the tests of those lines by reading them. Try the script [by hand](#by-hand) on a change of yours before you turn it on.

The clock runs while the script has a core, and stops while it has none. Recording gets half the time at most. The limit can stop a test file halfway. The report then lists its lines as not tried, unless another test runs them.

## A break that no test notices

The run goes back to `build` before the reviews start. The builder adds a test, or says why no test can tell. Each break goes back once. Breaks send a run back twice at most.

After that, the break stays in the report and the run goes on. Such a send-back starts no [fresh read](fresh_read.md).

A later round makes the breaks again. It skips one that a test noticed, where its lines stay the same. It does so even if no review read the report. The files can also have changed while the script ran. It keeps nothing from files that fail `qa`.

A file can hold two breaks with the same text. After any change to that file, the script tries both again.

## What can go wrong

Each test run gets a copy of the files, with no remote. Python reuses compiled code while a file has the same time and size. The script gives each broken file its own time. It gets an empty `HOME`, and no token in its environment. A test run finds no session bus, so `gh` can't reach your keyring. The copy holds no hidden acceptance test.

A broken check can still do harm, as the tests run as you. A test can then stop a process of yours. It can also read or write files outside the copy. An empty `HOME` stops neither.

Where the script fails, the run goes on. The report says why, and so does the `breaks` event. The output of the script is in `breaks.log`, with the [records](../../../../docs/reference/run-files.md#records).

The next `qa` starts the script again after a kill or a failure. The files can be the same. The new script first stops all that the old one left running. The new script also keeps the breaks that a test noticed. A script that reached its time limit gets no second start on the same files.

## By hand

Run this from `plugins/workshop` in a checkout of workshop:

```bash
python3 -c 'import sys; from workshop.breaking import main; sys.exit(main(sys.argv[1:]))' <base> <commit> \
    --repo <path> --command 'tests/test_*.py=python3 -m pytest {files}'
```
