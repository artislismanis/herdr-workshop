## The load of the machine

A tick logs what the machine does beside what the runs do, as a `machine` event. [Events](../../../../docs/reference/events.md#machine) lists the fields. [Choose how many runs go at once](../../../../docs/how-to/choose-run-limits.md) says what to do with them.

The event changes nothing, and no limit reads it. Grafana draws a chart from it.

### A tick logs before it takes the lock

The lock lets one command at a time change a run. A tick that waits too long for it still logs. Some ticks log nothing:

- One within five minutes of the last event. A timer that runs a second short can make a gap of ten minutes.
- One that stops early, such as where the lookup of a server name fails.
- The tick of a live check. It would log the same machine twice.
- Any tick on a machine with no `/proc`, such as a Mac.

The averages of the next event cover the gap. Where the clock moves back, the next tick logs one and counts from there.

### Processor use and waits are averages

`cpu` and the three waits are averages since the last event. Workshop saves the running totals of Linux in `machine.json`, in its state folder. A wait is the time in which at least one task waited, from `/proc/pressure`.

Each wait is a share of the time awake. Sleep doesn't stretch it. `seconds` does count sleep.

An event leaves out some fields at times:

- The averages and `seconds`: on the first event, after a restart and after damage to `machine.json`.
- `seconds` alone: where the clock moved back.
- A wait: where Linux has no file for it in `/proc/pressure`.
- `tests_running` and `tests_waiting`: where the pool of cores stays busy as the tick looks.

`load` is the figure of Linux over five minutes. After a longer gap, it covers the last five minutes alone.

### Who the counts take in

- `tests_running` and `tests_waiting` leave out a test run outside `workshop suite`.
- `agents` counts each Claude session on the machine, your own too.
