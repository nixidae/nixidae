# Daily test runs start at night

**Status: a proposal that waits.** nixidae/nixidae#2382, change 2. Change 1 of that issue lands
first. The waiting is measured until 2027-01-04, and then this is decided. Nothing here is built.

## The problem

Each source's tests run once a day on `main`, and once more on `pins/daily`, the branch that
tests newer pins. GitHub runs 20 Linux jobs at once for the organisation. A run that somebody
starts by hand while those daily runs are active waits: up to 18 minutes in the week from
2026-12-21 to 2026-12-28. Daily runs held 63 % of the runners during these waits.

The daily runs have cron lines between 02:41 and 05:56 UTC. GitHub starts them late: 7 hours in
the median that week, and between about 6 and 24 hours since 2026-11-20. So they run at noon.

In a replay of that week, the waiting added to runs by hand was 19.2 hours:

| | Hours |
| --- | --- |
| as it was | 19.2 |
| change 1 alone | 11.0 |
| daily runs at night alone | 8.9 |
| both | 5.1 |

The replay of the night has main's runs at 00:00 UTC and those of `pins/daily` at 03:00. The
design below starts both together. That is not replayed yet.

## What exists

- `nix/ci.nix` (`triggers`, `daily`) gives each source's workflow its cron line.
- `ciDailyWorkflows` in `default.nix` lists the daily workflows. It reads the cron lines, so it is
  empty when they go away. `cache.yml` and `links.yml` are written by hand, are not in the list,
  and keep their cron lines.
- `.github/workflows/pins.yml` runs `pins bump` at 01:17 UTC and `pins land` each three hours.
  `bump` moves the pins, pushes `pins/daily` and dispatches every daily workflow there. `land`
  compares each workflow's run on `pins/daily` with the newest completed run on `main`.
- A dispatch starts at once. Only cron lines are late.
- The concurrency group `pins` lets one `pins` run go at a time.

## Ways

| Way | For | Against |
| --- | --- | --- |
| **A. `pins` runs each hour, and the first tick of the night starts everything** | No new part, no new credential | GitHub drops ticks: 18 of 25 nights since 2026-12-03 had one between 22:00 and 04:00 UTC. The first 13 nights had 6, the last 12 had all |
| B. A systemd timer on one of our hosts | Exact | The host needs a GitHub token. With the host down, nothing runs |
| C. Earlier cron lines | One line changes | The delay moves between 6 and 24 hours, so the start moves too |
| D. A run on `main` or on `pins/daily`, not both | Halves the load | `land` needs both to tell a regression from an old fault |

GitHub has no priority between jobs. A wait timer of an environment has a fixed length, so it cannot
aim at a time of day. `workflow_run` after a push of main can give more ticks, and is the first
addition when A's ticks are too few.

**A, with B behind it.** The cron line of `pins` is late as well. A does not make a tick punctual. It
needs one tick in a window of six hours, and not more than one.

## The rule

Each hourly tick does three things in this order.

1. **Land,** as today. First, because `bump` leaves newer pins in the checkout, and because a bump
   replaces a branch that waits to land.
2. **Main's daily runs.** One question to GitHub: the runs on `main` that `github-actions[bot]`
   dispatched in the last 12 hours, or in the last 30 when it is not night (22:00 to 04:00 UTC).
   Each daily workflow that is not in the answer gets a dispatch.
3. **The bump,** when step 2 dispatched something in this tick, and the bot dispatched nothing on
   `pins/daily` in the last 12 hours. For the branch it dispatches each daily workflow, as today.

A dispatch counts as the attempt of the day, whatever its result: a run that failed, was cancelled
or ran out of time does not start again before the next night. A run by hand does not count.

12 hours, not 20: after a night with no tick, the 30 hours start the runs in the daytime, and the
next night must be able to take over again.

`ciDailyWorkflows` becomes a list that `nix/ci.nix` writes into a file next to the workflows, with
the check that all rendered files have. So a source that does not evaluate cannot stop the others.

The inputs `bump` and `land` for a start by hand stay.

## Who owns what

| State | Owner |
| --- | --- |
| Whether the daily run of a workflow was started | GitHub's list of runs; `pins` only reads it |
| The right to dispatch daily runs | the one `pins` run that holds the concurrency group |
| The branch `pins/daily` | `pins bump`, as today |

## When something goes wrong

| What | Result | What ends it |
| --- | --- | --- |
| No tick arrives in a night | The runs start by the 30-hour rule, in the daytime | the next night |
| GitHub runs no cron line at all | No daily runs, as with cron lines today | a person starts `pins` by hand |
| One dispatch on `main` fails | The others still go, and so does the bump. The tick ends red and names the workflow | the next tick dispatches only that one, and does not bump again |
| One dispatch on `pins/daily` fails | The others still go. `land` waits for the missing run | each tick dispatches what is missing on the branch's head, while the head is less than 30 hours old |
| The tick dies between steps 2 and 3 | No bump this night | the next night |
| `bump` finds nothing to move, or `nix flake update` fails | No runs on `pins/daily`. A failure ends the tick red | the next night; it is not tried again each hour |
| Two ticks at once | Not possible: the concurrency group | |
| GitHub's list cannot be read | The tick ends red and dispatches nothing. An error is never "no run" | the next tick |
| `pins` itself does not build or run | No daily runs at all, and a red tick each hour. Today each cron line stands alone, so this is worse than today | a repair of `pins`, or a start by hand of each workflow |
| A workflow is red on `main` | It is dispatched the next night. It does not hold the pins (`regressed`) | |
| Main's run is not complete when `land` compares | `land` uses the newest completed run on `main`, as today | the next tick |

**The worst that one fault can do** is that no daily run starts until somebody repairs `pins`. The
hourly red tick shows it.

**What gets worse:** GitHub sends the mail about a failed run to the person whose cron line or hand
started it. Runs that `pins` dispatches belong to `github-actions[bot]`, so nobody gets a mail about
them. The runs on `pins/daily` are like that already. The issue that lists the red daily runs
(nixidae/nixidae#1791) has to take over, and this must be settled before the build.

## Faults of today that the reviews found

These needed no part of this design, and each has a commit of its own:

- **A narrowed run counted as a full one.** `pins` knows a narrowed run by `[select: ...]` in its name.
  `vivarium: CI` (input `jobs`) and `pynixd: extended` (input `select`) set no such name. `nix/ci.nix`
  now gives it to each workflow with such an input.
- **A cancelled run on `main` was a baseline.** `land` read it as "red on main", so a real regression
  of that workflow did not hold the pins. `nixkube: tests` has 11 cancelled runs on `main` since
  2026-12-16. A newer run replaced 6 of them, and 5 of those say nothing: no job had failed yet. In
  the other 5 a job reached its time limit, which GitHub calls "cancelled" too, and that is a real
  result. `pins` now reads which it was.

## What is seen from outside

Each tick prints one JSON document: what landed, for each workflow whether it was due and what
happened, and what the bump moved. A tick ends red when a dispatch or the bump failed.

## The way there and back

1. `pins` gets an hourly cron line, and does what it does today. Count the nights with at least one
   tick between 22:00 and 04:00 UTC for a week. Fewer than 6 of 7: add `workflow_run`, or take B.
2. Replay the week with both sets of runs starting together at the first real tick of each night.
   Less than 3 hours gained over change 1: stop here.
3. The rule and the list, without cron lines, in one commit.

Back: revert the commit of step 3. The cron lines return with it.

## Tests

The rule is a pure function of the time, the list of daily workflows and the runs found. Its tests
need no network:

- the edges: 21:59 and 22:00, 03:59 and 04:00, 12 and 30 hours, and a night over midnight;
- a month of ticks with random gaps from a seed (hypothesis): no workflow is dispatched on `main` twice
  in 12 hours, and none waits longer than 30 hours plus the longest gap;
- the same month with a planted fault (no 12-hour rule) must fail;
- the real ticks since 2026-12-03: how many nights start both sets;
- a dispatch that fails at each position, on `main` and on the branch: the next tick completes the set and
  repeats none;
- a tick that dies after each step;
- an error from the list of runs: no dispatch, exit 1;
- a red, a cancelled and a timed-out run: no second dispatch before the next night;
- `land` runs before `bump`, on the pins that `main` holds.

## The reviews

Two fresh agents read the first version on 2026-12-28, one for faults (F), one for a simpler design (S).

| Finding | Taken? | Reason |
| --- | --- | --- |
| F, S: a gap of 3 hours needs two ticks in one night, and GitHub gave one. The bump would run in the daytime | yes | both sets start in one tick |
| F: runs by hand on `main` move the bump out of the night | yes | only the bot's dispatches count |
| S: ask for the bot's runs in one query, instead of paging through all | yes | it also removes narrowed runs from the question |
| F: a cancelled run suppresses the daily run | yes | the rule says what counts: the attempt |
| F: a partial dispatch on `pins/daily` is never completed | yes | each tick compares with the branch's head |
| F: a bump that moves nothing stays due each hour | yes | the bump runs only in the tick that started main's runs |
| F: `bump` before `land` evaluates the moved pins | yes | `land` is first |
| F: nobody gets a mail about a red daily run | open | see "What gets worse" |
| F: a broken `pins` or source stops every daily run | in part | the list is a file; a broken `pins` stays a risk |
| S: the evidence for the ticks was from a good period | yes | the table has all 25 nights |
| S: the marks for narrowed runs are a separate fix | yes | moved out, with the cancelled baseline |
| S: change 1 may be enough | yes | this waits for the measurement |
| S: a window of 20:00 to 05:00 catches 21 of 25 nights | no, for now | people still start runs at 20:00 UTC; step 1 measures first |
