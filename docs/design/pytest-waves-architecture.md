# pytest-waves architecture

Settled on 2026-12-01. It includes what was decided the same day in the review of candidate additions (pytest-waves-architecture-review.md), what came up in the stage 1 implementation and was decided the same day (open items 5 and 11), and the decision, made in the stage 2 implementation, on when the channel is removed (open item 2). It also includes what was decided on 2026-12-02: that a blocked wave has not started, which later wave parking takes, and that the difference in a run stopped with collection errors is kept (open item 11); from the stage 3 implementation the same day, the order in which the workers receive their first items (open item 1); and, from the stage 4 implementation the same day, where a worker reports a test that has a next item but no verdict (open item 4). From the stage 5 implementation on 2026-12-03, it includes how the scheduler tells that pytest-xdist has shut the workers down (open item 1). This document describes which components and hooks enforce the rules of the concept document (pytest-waves-concept.md) and the settled decisions. Bases are cited as a section of the concept document (concept §5.2) or as an item of the open items list in pytest-waves-architecture-open-items.md (open item 11). There are two verification statuses. Statements marked "verified by running" can be rechecked with `python verify_order_hook.py` or `python verify_interface.py` (pytest 9.1.1, sequential runs), or with the functional tests in `tests/` (`python -m pytest`). Statements marked "verified from source" were checked only against the source of pytest-xdist 3.8.0 and of its development version; the functional tests of stages 2 to 5 confirm them (§7; open item 9). Statements that the stage 2 tests exercised were changed to "verified by running" (2026-12-01), and so were those that the stage 3 and stage 4 tests exercised (2026-12-02) and those that the stage 5 tests exercised (2026-12-03).

## 1. Boundaries

* The public interface is documented only in the README: three settings, two markers and two options. This document covers the internals.
* Everything that is not in the README (the scheduler, the channel files, the module structure) is internal and changes along with pytest-xdist.
* pytest-xdist is an optional dependency. Without it, the scheduler and the channel are not used. The pytest-xdist hooks are implemented as optional hooks (`optionalhook`), so the plugin loads without pytest-xdist (verified by running).
* The only errors handled are configuration errors (concept §4.1, §4.2; open item 11), mismatched test lists between workers (concept §6.2), worker crashes (concept §5.5; open item 10) and tests that are missing a verdict (open item 4). `--dist`, the `xdist_group` marker, `--maxschedchunk`, workers on other machines and other plugins are not detected (open item 5).

## 2. Components

| Component | Responsibility | Runs in | Basis |
| --- | --- | --- | --- |
| Classification | Determines the wave and the group of each selected test. Finds configuration errors and identifies the runs that pytest-waves leaves alone | Sequential run, workers | Concept §4; open item 11 |
| Wave state | Takes the reports, determines the wave outcomes and gives the verdict for the next wave (run or block) | Sequential run, controller | Concept §5.1, §5.2, §5.3 |
| Ordering and skipping | Puts the tests in wave and group order at the very end of collection. Skips blocked tests | Sequential run, workers | Concept §5.4, §6.4; open item 5 |
| Scheduler | Assigns groups to workers. Detects the barrier and performs parking | Controller | Concept §6.2, §6.3; open item 1 |
| Channel | Carries the classification from the workers to the controller and the verdicts from the controller to the workers | Controller, workers | Open item 2 |

The first three components (classification, wave state, and ordering and skipping) run the same code in sequential and parallel runs. This is how the outcome is kept independent of the execution mode (concept §6.4).

* Classification
  * A test's wave is the name in its closest `wave` marker or, if it has none, `waves_default`. Its group is determined by its closest `wave_group` marker; if it has none, its group is its module. With `by="class"`, functions outside a class are grouped by module, and the tests of a nested class are grouped by the class that directly contains them. With `by="function"`, the parametrized tests of one function form one group. The same key in different waves gives different groups (concept §4.3; open item 11).
  * If all three settings are empty and no selected test has a `wave` or `wave_group` marker, pytest-waves leaves the run alone, and the other components do nothing (concept §4; verified by running).
  * There are four configuration errors: declaring the same wave name twice in `waves`; using an undeclared wave name in a marker, in `waves_default` or in `waves_continue_on_failure`; having a test without a wave while `waves_default` is unset; and writing a marker in a form other than the one the README shows (concept §4.1, §4.2; open item 11; verified by running).
  * In a sequential run, a configuration error ends the run with `pytest.UsageError`. In a parallel run, the workers do not raise the error but send it through the channel, and the controller reports it once (open item 11; verified by running).
* Wave state
  * Reports whose outcome is failed or error count as failures, including those from setup and teardown. Skips and expected failures do not count (concept §5.1; verified by running).
  * The verdict for a wave depends on the previous wave: run if the previous wave passed; if it failed, run only if that failed wave is listed in `waves_continue_on_failure`; block if it was blocked. The verdict is given once for each wave and never changes (concept §5.1, §5.2, §5.3; verified by running).
  * The skip reason names the wave that caused the block: the first failed wave among the waves without continue on failure (open item 6; verified by running).
  * A sequential run asks for the verdict at the very start of a test's setup; by then, all earlier waves have finished. In a parallel run, the controller gives the verdicts: the verdict for the first wave before assignment starts, and each later verdict at the barrier (verified by running).
* Scheduler (open item 1; verified by running: the tests of stages 3 to 5 exercise every statement below)
  * The unit of assignment is the group. All tests of a group are sent to one worker (concept §2.2; verified by running).
  * A pytest-xdist worker runs a test it has received only after it receives the next item or the shutdown command. Each worker is therefore always sent the test it is to run plus a next item or the shutdown command. The next item is the next remaining test of the worker's group; once that group has no tests left, the scheduler sends the first of these that applies:
    1. If the current wave has a group that has not been assigned, the first test of that group. Within a wave, groups are taken in collection order.
    2. Otherwise, the first test of an unassigned group of the nearest later wave that still has an unassigned group. This is parking. Choosing from a more distant wave first could leave no worker for the nearer wave, which could deadlock.
    3. Otherwise, the shutdown command instead of a next item. The worker runs its last test and exits, and that worker's session fixtures are torn down at that point.
  * At the start, every worker first receives the test it is to run, chosen by the same three rules, and only then its next item. So the groups of a wave are spread over the workers (concept §6.2). A worker for which no group is left receives the shutdown command at once. (This bullet and the one before are verified by running.)
  * Nothing is sent to a parked worker until the verdict for the wave of its parked test is written, because any item sent would make the worker run the parked test. The waiting happens where a worker normally waits for its next item, so it does not count toward the duration or the timeout of any test (concept §6.3). (Verified by running: the parked test runs, or is skipped in a blocked wave, only once its worker has been sent what comes after it, and the waiting does not count toward its duration.)
  * The barrier is reached when the completion events of all tests of the current wave have arrived. The scheduler writes the verdict for the next wave to the channel and then sends each worker parked on that wave its next item, or the shutdown command if there is none. A blocked wave goes through the same steps, and the workers report its tests as skipped (concept §2.3, §5.4). (Verified by running. A wave without selected tests gets its verdict and is passed at once.)
  * If a worker's test list differs from that of the first worker, the run ends with `pytest.UsageError`. The classification of a single worker is used (concept §6.2; open item 2; verified by running).
  * When a worker crashes, the scheduler returns the first of that worker's pending items as the crash item, but only if the wave of that item has started. A blocked wave has not started (concept §5.1, §5.2). Since the worker restart limit is set to 0, pytest-xdist reports the crash item as failed and ends the run (concept §5.5). (Verified by running.)
  * If a worker that has no crash item to return goes down with an error, pytest-xdist reports no failure. This is the case for a worker with no pending items, and for a worker whose pending items all belong to waves that have not started (a parked worker, or a worker handling a blocked wave). In that case, one failed collection report is issued for that worker, so that the run fails. A parked test has never run, so it is not reported (concept §5.4, §5.5; open item 10; verified by running).
  * Once pytest-xdist has sent the shutdown command to all workers, whether because the run was stopped or because a worker crashed, the scheduler writes no more verdicts and sends no more items. pytest-xdist keeps passing on reports and completion events until all workers have exited, so without this rule a barrier could be reached and a later wave could start (concept §5.4, §6.3). The scheduler tells this by the shutdown flag of every worker it has: it sends the shutdown command itself only to a worker for which no group is left, never to one that has or waits with a test of a later wave (open item 1; verified by running).
* Channel (open item 2)
  * The channel is a set of files in a temporary directory that belongs to the session alone, and it works only on a single machine. The controller creates it when it starts the first worker and passes its path to the workers through `pytest_configure_node`. A run that starts no workers does not create it. Each file is written only once, under a temporary name that is then renamed (verified by running).
  * A worker writes its classification, or its configuration error, when it finishes collection. The files are told apart by a number that the controller gives each worker when starting it and passes along with the path. Worker ids are strings that the user can choose, so they are not used in file names. In a run that pytest-waves leaves alone, the workers write nothing. Whether a run is left alone is known only after the workers have finished collection, so the directory is always created in a parallel run unless pytest-waves is turned off (verified by running).
  * The controller writes one verdict for each wave; for a block, it also writes the wave that caused it. The verdict files are told apart by the position of the wave in the declaration of `waves`: wave names are strings that the user writes, so they are not used in file names (open item 2; verified by running).
  * The controller removes the directory when pytest cleans up the configuration. That is after the session-finish hooks, so pytest-xdist has already ended all workers. The directory is removed even in a run that fails while starting its workers and therefore never calls the session-finish hooks (verified by running).

## 3. Execution flow

* Sequential run (verified by running)
  1. Classification happens at the very end of collection (`pytest_collection_finish`). A configuration error ends the run; in a run that pytest-waves leaves alone, pytest-waves does nothing further. Otherwise, the ordering is applied. Every other reordering (`--ff`, `--nf`) is done by then, so the wave order stays intact (open item 5).
  2. At the very start of each test's setup, the plugin asks the wave state for the verdict; if the wave is blocked, it skips the test before any fixture is set up. Each report is fed into the wave state.
* Parallel run (verified by running: the tests of stages 2 to 5 exercise every step)
  1. If `waves` is declared, the controller installs the scheduler and sets the worker restart limit to 0. pytest-xdist creates the scheduler before it handles any worker's test list, so this decision is based on the configuration alone. (Verified by running: installing the scheduler, that pytest-xdist creates it before it handles any test list, and the restart limit.)
  2. At the very end of collection, each worker writes its classification to the channel and applies the ordering. The pytest-xdist worker then sends the collection-finished event with its test list. (Verified by running: this event comes after the classification is written, and the order tests of stage 3 show that the list it sends is the reordered one.)
  3. When the controller receives a worker's collection-finished event, it reads the classification and ends the run if there is a configuration error. The collected tests have not reached the scheduler yet, so no test has run. A run without a `waves` declaration also passes this point, so a run that uses markers without declaring waves fails here (concept §4; verified by running). Once pytest-xdist has begun to stop the run, it no longer reaches this point. So when a run with collection errors is stopped with `-x` or `--maxfail`, pytest's stop ends it and the configuration error is not reported. A sequential run ends with the configuration error even then. This is kept as a known difference: both runs fail without running any test, and without the stop they end the same way (open item 11).
  4. The scheduler assigns the groups as described in §2 (verified by running).
  5. When a worker starts a test, it reads the verdict for that test's wave from the channel. If the verdict is run, the test runs; if it is block, the test is skipped at the very start of its setup. Without a verdict, there are two cases. A test released by the shutdown command has no next item; it is not run and not reported. A test that has a next item but no verdict indicates a malfunction, and it is reported as an error (open item 4): its setup fails at the very start, where a blocked test is skipped, and its teardown runs as for any test. (Verified by running.)
  6. The controller feeds the workers' reports into the wave state. A test's completion event arrives after all of its reports, so at the barrier the wave outcome is missing nothing (verified by running).
* Stopping and crashes (verified by running, except the interrupts, which are verified from source)
  * When pytest stops the run with `-x` or `--maxfail`, pytest-xdist sends the shutdown command to all workers. Each worker runs the items it has already received and exits, except a worker that stops on its own, as one does when its own failures reach the limit of `-x` or `--maxfail`: it stops right after that test, and the items it has received stay unrun (pytest-waves-architecture-review.md, §5). An interrupt of the controller (Ctrl-C) does not go through the shutdown command: pytest-xdist leaves its run loop at once and ends the workers when the session finishes. A worker that is interrupted itself is handled as a crashed worker (§2). In none of these cases is a verdict written afterwards (§2), so a parked test does not run and is not reported. For this reason, teardown errors of the fixtures left over are not handled separately (concept §5.4, §6.3). (Verified by running with `-x`, which is `--maxfail` with a limit of 1. No test exercises the two interrupts; a scratch run checked the interrupt of the controller, §7.)
  * A worker crash ends the run as described in §2. If a worker dies while it is parked, the waiting test is not reported, and an error is reported for the worker. A worker that dies while handling a blocked wave also gets an error reported for the worker. (Verified by running.)
* Options
  * `--waves-plan` prints the plan at the very start of the run phase and runs no tests. It is independent of the decision whether pytest-waves is on or off, so no tests run even when pytest-waves is turned off or leaves the run alone. In those two cases there is no plan to show, so a single line says so instead (open item 5). If collection errors make pytest stop the run (that is, without `--continue-on-collection-errors`), nothing is printed, and pytest is left to stop it (concept §8.1; verified by running). With pytest-xdist, distribution is turned off in the configuration phase, so the run takes the sequential path (verified by running).
  * `--no-waves` registers only the markers and the settings and does none of the above, except that `--waves-plan` still runs no tests and prints its one-line notice (concept §8.3; verified by running).

## 4. Integration points with pytest and pytest-xdist

| Integration point | Used for | Public? | Verified |
| --- | --- | --- | --- |
| `pytest_addoption`, `parser.addini`, marker registration in `pytest_configure` | Two options, three settings, two markers | Public | By running |
| Sorting `session.items` in `pytest_collection_finish` (tryfirst) | Classification, ordering | The hook is public; sorting inside it is undocumented | By running |
| `pytest_runtest_setup` (tryfirst), `pytest.skip`, `pytest.fail` | Skipping blocked tests; reporting a test that has a next item but no verdict as an error | Public | By running |
| `pytest_runtest_logreport` | Wave state | Public | By running |
| `pytest_runtestloop` (tryfirst) | The plan | Public | By running |
| `session.testsfailed` and the value of the `continue_on_collection_errors` option | Checking for collection errors before printing the plan | Undocumented; the same condition that pytest's run phase checks | By running |
| `write_line` of the terminal reporter plugin (`terminalreporter`) | Printing the plan | Looking up a plugin by name is undocumented; pytest-xdist does the same | By running |
| `pytest.UsageError` | Configuration errors, test list mismatch | Public | By running (collection and run phases, the controller's configuration errors and test list mismatch) |
| `pytest_runtest_protocol` (tryfirst, workers) | Not running tests that have no verdict | Public | By running |
| `pytest_xdist_make_scheduler` | Installing the scheduler | Public | By running |
| Calls the scheduler receives and its attributes | Assignment, barrier, worker crashes | Undocumented | By running |
| Sending items and the shutdown command through the worker object | Assignment, parking | Undocumented; the built-in schedulers do the same | By running |
| The shutdown flag of the worker object | Sending nothing more to a worker that has received the shutdown command; telling that pytest-xdist has sent the shutdown command to all workers | Undocumented; the built-in schedulers use it for the first | By running |
| `pytest_configure_node`, worker input | Passing the channel path and the worker number; telling whether a process is a worker; the number of workers, for the scheduler | Public | By running |
| `pytest_xdist_node_collection_finished` | Reading the classification, configuration errors | Public | By running |
| A function registered for config cleanup (`add_cleanup`) | Removing the channel | Public | By running |
| `pytest_testnodedown`, issuing a failed collection report | Worker crashes without a crash item | The hook is public; issuing a collection report directly is what the built-in schedulers do | By running |
| Overwriting option values (worker restart limit, distribution mode) | Worker crashes, the plan | Undocumented | By running |

* The calls the scheduler receives are add_node, remove_node, add_node_collection, schedule, mark_test_complete and remove_pending_tests_from_node; its attributes are nodes, tests_finished, collection_is_completed and has_pending. The pytest-xdist development version passes a third argument to add_node_collection, so the scheduler accepts it as an optional argument from the start (open item 9).
* tests_finished is true only after the completion events of all tests have arrived. pytest-xdist sends the shutdown command to all workers when this value is true, so defining it as the built-in schedulers do (true when every worker has fewer than two pending items) would release parked tests without a verdict (open item 1).
* has_pending is false until the scheduler hands out the tests, as with the built-in schedulers. Only then does pytest-xdist print its line with the number of workers and tests (concept §7.1).
* pytest-xdist starts the workers before it creates the scheduler, so the number of workers that the controller has configured by then is the number of test lists the scheduler waits for.
* pytest-xdist calls schedule each time a worker's test list arrives once collection_is_completed is true. Only a worker that replaces a crashed one sends a later list, and with the restart limit of 0 no worker is replaced, so schedule is called once (verified by running).
* pytest-xdist reads the worker restart limit once, when it creates the distributed session. The limit is therefore changed before that, in the configuration phase, ahead of pytest-xdist (open item 1; verified by running).

## 5. Source layout

The modules live in `src/pytest_waves/`, and the plugin is registered under the name `waves`. Tests live in `tests/` (open item 12).

| Module | Responsibility |
| --- | --- |
| `plugin.py` | Options, settings and markers. Ordering and skipping, the plan, turning off. With pytest-xdist, connects the scheduler and the channel |
| `classify.py` | Classification |
| `state.py` | Wave state |
| `scheduler.py` | Scheduler |
| `channel.py` | Channel |

## 6. Functional tests

The tests are written with pytest's pytester. The parentheses name the assumptions that each test exercises (open item 9).

* Tests for both execution modes, run sequentially and in parallel (concept §6.4)
  * Order: wave order, order within a group, order after `--ff`
  * Configuration: the four configuration errors, a run that is left alone, `--no-waves`
  * Failure handling: blocks and their reason, cascading blocks, continue on failure, teardown errors, skips and expected failures, a wave without selected tests, `-x`
  * Plan: output, running no tests, collection errors, the notices for a run that is turned off or left alone
* Tests for parallel runs only
  * No test of a later wave starts before the last test of the earlier wave has finished. The tests of a group run in order on one worker, whatever `--dist` says, and a single worker runs the tests in the order of a sequential run (the scheduler interface).
  * A parked test runs after its wave has started, and the waiting time does not count toward its duration. In a blocked wave, it is reported as skipped. This is checked with a scenario in which one worker waits while another runs the last test, and with a scenario in which a wave without selected tests lies between the current wave and the wave of the parked test (how a worker waits for its next item; the meaning of tests_finished).
  * If there are more workers than groups, the surplus workers finish first (a normal shutdown requires that no items are pending).
  * With `-x`, a test that was waiting is not reported. The same holds in a scenario where, after the stop, the remaining tests of the current wave finish and the barrier is reached (the shutdown command appended to the end of the queue; items released by the shutdown command; completion events after the shutdown command).
  * A run whose workers have different test lists ends with an error.
  * A test that has a next item but no verdict is reported as an error (a test released by an item has a next item).
  * On a worker crash, one failure is reported, the run ends and no later wave starts (the report of the crash item; a restart limit of 0).
  * When a worker with no pending items, a parked worker or a worker handling a blocked wave goes down with an error, one error is reported for the worker and the run fails. The waiting test is not reported (the hook called when a worker goes down; how a run without a crash item ends).
  * A configuration error is reported only once, including in a run that uses markers without declaring waves (the place where pytest-xdist calls the collection-finished hook; a UsageError raised in the controller).
  * Once a worker has finished collection, its classification or its configuration error is in the channel, also when the worker's id cannot be used as a file name. In a run that is left alone, the channel is empty (worker input; the order of the end-of-collection hooks).
  * The workers find the verdict for a wave also when the wave's name cannot be used as a file name.
  * Runs in which no worker can write (sequential runs, the plan, runs with pytest-waves turned off) create no channel. The channel exists until the workers have exited, and nothing of it remains after the run. Nothing remains either after a run that failed to start a worker (the point at which pytest cleans up the configuration).
  * A run that is left alone keeps pytest-xdist's own distribution.
  * `--waves-plan` given with `-n` only prints the plan (the point at which pytest-xdist creates the distributed session).

## 7. Implementation order

1. Sequential run: classification, wave state, ordering and skipping, the plan, turning off. The prototype conftest in `verify_order_hook.py` is the starting point.
2. Parallel collection: turning distribution off when the plan is requested with `-n`, the channel, workers writing their classification, the controller reporting configuration errors.
3. Scheduler: comparing the test lists, assigning groups, the barrier, parking.
4. Verdicts: the controller writing verdicts; workers reading verdicts and skipping.
5. Stopping and worker crashes.

Each stage is finished when its tests from §6 pass and the mutation check (§6 of pytest-waves-architecture-plan.md) has been run, with every undetected change handled. From stage 2 on, an environment with pytest-xdist is required (§6 of pytest-waves-architecture-plan.md explains how to set it up). What to check during implementation (the channel's file names and cleanup, integration points to add to the table in §4) is listed in §6 of pytest-waves-architecture-review.md.

The tests of stages 2 to 5 are listed below (2026-12-01). Tests for both execution modes also run in parallel from the stage listed; before that stage, they run sequentially only. Tests for parallel runs only are written in the stage listed.

| Stage | Tests for both modes that gain a parallel run | Tests for parallel runs only |
| --- | --- | --- |
| 2 | Plan, configuration | `--waves-plan` given with `-n`. Reporting a configuration error only once. What is in the channel. When the channel is created and when it is removed |
| 3 | Order | Order between waves and one worker per group. Running parked tests and their waiting time. Surplus workers. Mismatched test lists between workers. Distribution in a run that is left alone |
| 4 | Failure handling (`-x` in stage 5) | Skipping tests parked on a blocked wave. The error for a test without a verdict. Verdicts for waves whose names cannot be used as file names |
| 5 | Failure handling: `-x` | Tests that are waiting at `-x`. Worker crashes. The error for a worker without a crash item |

* Stage 2 starts with `--waves-plan` given with `-n`. That run turns distribution off and takes the sequential path (§3, Options), so it does not depend on the channel or the scheduler.
* From the parking test of §6, skipping in a blocked wave is split off into stage 4, because it can be observed only once there are verdicts.
* The test of distribution in a run that is left alone checks the condition for installing the scheduler (§3, Parallel run, step 1), so it belongs to stage 3. In stage 2, the configuration tests for both modes cover a run that is left alone in parallel.
* The two `-x` tests check the rules that apply after the shutdown command (§2, Scheduler; §3, Stopping and crashes), so they belong to stage 5.

Stage 1 was implemented on 2026-12-01 (pytest 9.2.0 and 9.1.1). The tests for both modes from §6 are in `tests/`, and they run pytest through `run` in `tests/conftest.py`. Parallel runs are added in that one place.

Stage 2 was implemented on 2026-12-01 (Python 3.13.5 and 3.14.6; pytest 9.2.0 and 9.1.1; pytest-xdist 3.8.0 and the development version 5467a24. The tests also pass with pytest-xdist 3.6.1).

* Of the tests for both modes, the configuration and plan tests carry a module-level mark and run both sequentially and in parallel (with two workers). The tests for parallel runs only are in `tests/test_parallel.py` and `tests/test_channel.py`.
* The stage 2 tests were the first to exercise five "verified from source" statements: when pytest-xdist creates the distributed session, that the worker input reaches the workers, that a worker sends the collection-finished event only after writing its classification, that the collection-finished hook is called before the collected tests reach the scheduler, and that a UsageError raised in that hook ends the run. The source reading had missed one condition, and a missed condition counts as a wrong assumption: once pytest-xdist has begun to stop the run, it no longer calls the collection-finished hook (§3, Parallel run, step 3). Because of this, one kind of run behaves differently from the sequential run; on 2026-12-02 this was kept as a known difference (open items 9 and 11).
* The code up to stage 2 does not yet handle distribution and blocking in parallel runs. pytest-xdist distributes the tests, and each worker blocks based only on the outcomes of the tests it ran itself. Stages 3 and 4 change this.

Stage 3 was implemented on 2026-12-02 (Python 3.14.10; pytest 9.2.0; pytest-xdist 3.8.0).

* Of the tests for both modes, the order tests carry a module-level mark and run both sequentially and in parallel. The tests for parallel runs only are in `tests/test_parallel.py`.
* The stage 3 tests were the first to exercise the scheduler interface, the statements on assignment, parking and the barrier (§2), the installing of the scheduler when `waves` is declared (§3, Parallel run, step 1) and the reordered test list (step 2). They behaved as read in the source, but the source reading had missed one condition, and a missed condition counts as a wrong assumption: step 1 said that pytest-xdist creates the scheduler before the workers collect. pytest-xdist starts the workers one after another and creates the scheduler only then, so some workers may have finished collecting by that time: with `-n 8`, four workers had. What step 1 relies on holds: pytest-xdist handles a worker's test list only after it has created the scheduler. The statement was corrected on 2026-12-02 (open item 9). The shutdown flag of the worker object and the number of workers were added to the table in §4.
* The rules of §2 did not say how the workers receive their first items. Every worker first receives the test it is to run, and only then its next item (concept §6.2; open item 1).
* The surplus-worker test shows that workers without a group end at once and that the run ends normally. At a normal exit, pytest-xdist checks that the scheduler returns no item for the worker. The scheduler of stage 3 returns none for any worker that exits, so this check comes into play with stage 5, when the scheduler returns the crash item (§2).
* The code up to stage 3 does not yet handle blocking and worker crashes in parallel runs. Each worker blocks based only on the outcomes of the tests it ran itself. After a worker crash, pytest-xdist starts a replacement worker, because the restart limit is not yet 0, and calls schedule again when its test list arrives (§4). The scheduler then plans the tests anew, so tests run twice, a wave can start before the earlier one has ended, and the crashed test is not reported. In scratch runs with one test that ended its worker (2026-12-02), the run ended with an internal error ("Unexpectedly no active workers available") with two workers, and passed with three. Stages 4 and 5 change this.
* A run in `tests/` that has not ended after 20 seconds is interrupted (not on Windows), so that a change that makes a parallel run hang ends in failed tests (§6 of pytest-waves-architecture-plan.md).

Stage 4 was implemented on 2026-12-02 (Python 3.14.10; pytest 9.2.0; pytest-xdist 3.8.0).

* Of the tests for both modes, the failure-handling tests run both sequentially and in parallel, except the `-x` test, which gets its parallel run in stage 5. So each of them carries the mark, not the module. The tests for parallel runs only are in `tests/test_parallel.py` and `tests/test_channel.py`.
* The stage 4 tests were the first to exercise the verdicts: the controller gives the verdict for the first wave before assignment starts and each later verdict at the barrier, from the reports of all workers, and has every report of a wave at its barrier (§2, Wave state and Scheduler; §3, Parallel run, step 6); a worker reads the verdict when it starts a test and tells a test released by an item from one released by the shutdown command by whether the test has a next item (step 5). All behaved as read in the source (open item 9).
* The rules of §3 (step 5) did not say where a worker reports a test that has a next item but no verdict. Its setup fails at the very start, where a blocked test is skipped, so pytest reports it as it reports any error, and its teardown runs (open item 4).
* The verdict files are named after the position of the wave in the declaration (pytest-waves-architecture-review.md, §3.1; open item 2). The test with wave names that cannot be used as file names was added to §6 and to stage 4 in the table above on 2026-12-02.
* A missing verdict never occurs in a correct run, so the test of the error changes the controller, which runs in the test's process, so that it does not write the verdict for one wave. The tests of that wave that were released by an item are reported as errors, and the last one, released by the shutdown command, is not reported. So the one test shows both cases of step 5.
* The mutation check showed that no test noticed when the runtest hook of the workers lost its tryfirst (§4). A test was added in which a conftest file below the root directory, which pytest registers after pytest-waves, implements that hook: it does not see the test that is left out.
* The code up to stage 4 does not yet handle stops and worker crashes in parallel runs. The scheduler still writes verdicts after pytest-xdist has sent the shutdown command (§2, Scheduler). In scratch runs with `-x` in which the barrier was reached after the stop (2026-12-02), the waiting test was reported as skipped in 3 of 12 runs and not reported in the other 9, while a sequential run does not report it. After a worker crash, pytest-xdist starts a replacement worker and the scheduler plans the tests anew, as in stage 3. In scratch runs with a test that ends its worker, each replacement took that test again until pytest-xdist's limit of crashed workers was reached (8 with two workers, 12 with three); the run ended with exit code 0, without reporting the crash and without running the later wave. Stage 5 changes this.
* Scratch runs during stage 4 showed that a statement in §3 (Stopping and crashes) had missed a condition, and a missed condition counts as a wrong assumption: it said that after a stop each worker runs the items it has already received and exits. With `-x`, the worker whose own failure reached the limit stopped right after that test and did not run the next test of its group, which it had received (3 of 3 runs, and 5 of 5 in a run with three waves); the other worker ran every item it had received. The review of stage 4 found two more conditions in the source of pytest-xdist 3.8.0. A worker checks after each test whether its session is to fail or to stop, so it also stops on its own when a plugin stops its session. And an interrupt does not go through the shutdown command: an interrupt of the controller ends its run loop at once, and an interrupted worker is handled as a crashed one. The statement was corrected on 2026-12-02 (open items 1 and 9). It stays "verified from source": a scratch run cannot be rechecked as the scripts and the tests in `tests/` can, and the `-x` tests of stage 5 confirm it.
* A scratch run checked the interrupt of the controller before it was written down (2026-12-02, 3 of 3 runs): a worker sent SIGINT to the controller while the other worker waited with a parked test. The run ended with exit code 2 after about 3.5 seconds. Only the test that had finished before the interrupt was reported. The test that sent the signal ran to its end and was not reported, neither parked test ran or was reported, both workers reached the end of their sessions, and the channel was removed.

Stage 5 was implemented on 2026-12-03 (Python 3.14.10; pytest 9.2.0; pytest-xdist 3.8.0).

* Of the tests for both modes, the `-x` test now runs in parallel as well, so the mark is back on the module of `tests/test_failure.py`. Its expected outcomes differ by mode (pytest-waves-architecture-review.md, §9). In the parallel run, the worker whose test failed stops right after it, and the other worker still runs `test_more`, which it was sent together with the item after it before any test ran (concept §5.4). pytest-xdist ends a run that pytest stopped as interrupted (exit code 2), and the sequential run ends as failed (exit code 1). The tests for parallel runs only are in `tests/test_parallel.py`.
* The stage 5 tests were the first to exercise the worker restart limit (§3, Parallel run, step 1; §4), the crash item and the error for a worker without one (§2, Scheduler), the rule after the shutdown command (§2, Scheduler; §3, Stopping and crashes), the shutdown flag of the worker object, the hook called when a worker goes down and the check that pytest-xdist makes at a normal exit (§4; see stage 3 above). All behaved as read in the source (open item 9).
* The rule after the shutdown command did not say how the scheduler tells that pytest-xdist has sent the shutdown command to all workers. It reads the shutdown flag of every worker it has (§2, Scheduler; open item 1).
* In the test in which the barrier is reached after `-x` has stopped the run, the shutdown command releases the waiting test right after the last test of its wave has ended, at the moment the controller would write the verdict. A conftest file makes the test wait before pytest-waves looks for the verdict, so that without the rule it would find the verdict every time; in the scratch runs of stage 4, without the wait, it found it in 3 of 12 runs. The test of a worker that goes down with no item left uses the same wait.
* The restart limit is set only when `waves` is declared (§3, Parallel run, step 1). A test without a line in §6 checks that a run that is left alone keeps pytest-xdist's restarting of crashed workers (concept §4, §8.3); without it, no test would notice the limit being set in every parallel run.
* The interrupts in §3 (Stopping and crashes) stay "verified from source": no test of §6 exercises them. A scratch run of stage 4 checked the interrupt of the controller.

## 8. Concept cross-check

| Concept | Rule | Handled by |
| --- | --- | --- |
| Concept §2.1, §2.3 | Waves run in the declared order; the next wave starts only after the previous one has finished | Ordering (sequential), the scheduler and verdicts (parallel) |
| Concept §2.2 | The tests of a group run one at a time, in order and consecutively, on one worker | Ordering, scheduler |
| Concept §4 | A run that uses no configuration is left alone | Classification |
| Concept §4.1, §4.2 | Configuration errors are reported during collection | Classification; the controller's report |
| Concept §4.3 | Forming groups | Classification |
| Concept §5.1, §5.2, §5.3 | Wave outcomes, blocking, continue on failure. The current wave runs to the end | Wave state |
| Concept §5.4 | Blocked tests are skipped with a reason; tests not run because of a stop are not reported | Skipping; workers reading verdicts; the scheduler writing no verdicts after the shutdown command |
| Concept §5.5 | A worker crash ends the run | The scheduler, the restart limit, the error reported for a worker without a crash item |
| Concept §6.1, §6.4 | Sequential and parallel runs follow the same rules and give the same results | Classification and wave state sharing the same code; the tests for both modes in §6 |
| Concept §6.2 | Taking over distribution and checking each worker's test list | Scheduler |
| Concept §6.3 | Parking | The scheduler, the channel, workers reading verdicts |
| Concept §7.1 | Node ids, outcomes and reporting are not changed | Skips through `pytest.skip`; all other reporting is left untouched |
| Concept §8.1 | The plan is printed and no tests run | The plan |
| Concept §8.2 | The rules apply even when only some tests are selected | Classification looks only at the selected tests |
| Concept §8.3 | When turned off, pytest-waves does not intervene | Turning off |

Concept §7.2, §7.3 and §7.4 describe what pytest-waves does not do, so no component handles them. The README states them.
