# pytest-waves architecture open items

This list records the items that the concept document (pytest-waves-concept.md) left to the implementation phase. The recommendations for all items were settled on 2026-11-30, and the list was cleaned up on 2026-12-01, when the architecture document (pytest-waves-architecture.md) was settled. The same day, the decisions from the review of candidate additions (pytest-waves-architecture-review.md) were added to items 1, 2, 4, 9 and 10; the four questions that came up in the stage 1 implementation were decided and added to items 5, 6 and 11; and what was decided and tried out during the stage 2 implementation was added to items 2, 9 and 11. On 2026-12-02, the question that the stage 2 implementation had left open was decided and added to item 11. The settled rules are in the architecture document and the README. This list keeps the rationale, the rejected alternatives and the record of what was left out of the first release. The architecture document cites the item numbers as its basis, so the numbers do not change.

The pytest and pytest-xdist behavior cited as rationale was checked on 2026-11-20 against the documentation and source of the versions current at the time (pytest 9.2.0, pytest-xdist 3.8.0, pytest-timeout 2.4.0), and checked again on 2026-11-30 (there were no new releases; for pytest-xdist, the source of the development version was read). On 2026-12-01, the source of the pytest-xdist development version and the pytest 9.2.0 changelog were read again. The same day, the review downloaded the sources of pytest-xdist 3.8.0 and the development version and compared them. Implementation stages 2 to 5 confirm this behavior again by running it (item 9).

What was left out of the first release is recorded in items 3, 4, 5 and 10. After changing the documents, check the references and quotations with `python check_docs.py`.

## 1. Parking implementation details

* The rules are in architecture §2 (Scheduler) and §3 (Parallel run; Stopping and crashes). The underlying concept is concept §6.3.
* Rationale: a pytest-xdist worker runs a test it has received only after it receives the next item or the shutdown command. The shutdown command is appended to the end of the queue.
* Rationale (2026-12-01 review): pytest-xdist sends the shutdown command to all workers when the scheduler's tests_finished is true. Even after sending the shutdown command because of a stop or a worker crash, it keeps passing reports and completion events to the scheduler until all workers have exited. 3.8.0 and the development version behave the same.
* Rejected alternatives
  * Having a parked test wait for its verdict inside the runtest protocol. The wait would count toward that test's duration and timeout (concept §6.3).
  * Parking on groups of more distant waves first. There might be no worker left for the nearer wave, which could deadlock.
  * Sending all tests of a group to one worker at once (2026-12-01). Before it acts on the shutdown command, a worker runs every item it has received, so even after `-x` stopped the run, the group would run to the end.
  * Giving verdicts even after pytest-xdist has sent the shutdown command to all workers (2026-12-01; at first this was prevented only after a worker crash, and the same day it was extended to stops). A later wave could occasionally start after a stop or a crash (concept §5.4, §5.5).
  * Defining tests_finished as the built-in schedulers do (2026-12-01). It becomes true when every worker has fewer than two pending items, so a parked test would be released without a verdict and the run would end without running it.
  * Recording worker states (running, waiting, finished) separately (2026-12-01). They follow from the items sent to each worker and from whether the shutdown command has been sent, so keeping them separately only adds places where the two can disagree.

## 2. Channel between the controller and the workers

* The rules are in architecture §2 (Channel, Scheduler).
* Rationale: the public paths of pytest-xdist cannot carry the data. The collection-finished event carries only node ids, passing collection reports are not sent, the controller rejects unknown events, and the only commands the controller sends are the runtests family, shutdown and steal.
* Rationale: each file is written once and never overwritten, which avoids failures on Windows when replacing a file that is open.
* Rationale: pytest-xdist checks that all workers have the same test list only inside its built-in schedulers. The pytest-waves scheduler therefore compares them itself (concept §6.2).
* Rejected alternative: wrapping pytest-xdist internals (the worker's command handling, the controller's event handling) to piggyback on pytest-xdist's existing execnet channel. This would also work for remote workers, but it could break with any pytest-xdist release.
* Rejected alternative (2026-12-01): adding a protocol layer or rules for identifying data to the channel. The channel carries two kinds of values, each written once, and their order is determined by the order of pytest-xdist's commands, not by the files.
* When the channel is removed (2026-12-01, stage 2 implementation): when pytest cleans up the configuration. That is after the session-finish hooks, so pytest-xdist has already ended all workers. If the session fails to start, pytest does not call the controller's session-finish hooks but still cleans up the configuration, so the directory does not remain after such a run either. A worker that started earlier may still be alive at that point; it just cannot use the channel. A functional test checks this with a run in which the second worker cannot be started.
* Known cost (2026-12-01, stage 2 implementation): if the controller dies without a chance to clean up (SIGTERM, a forced kill), the directory remains in the temporary directory. The next run does not remove it. A run ended by an interrupt (Ctrl-C) does remove it (tried with pytest-xdist 3.8.0).
* Names of the classification files (2026-12-01, stage 2 implementation): each file is named after the number that the controller gives a worker when starting it. A worker id is a string that the user can choose in `--tx`. This is the same reason the verdict files are not named after wave names (pytest-waves-architecture-review.md, §3.1).
* Rejected alternatives (2026-12-01, stage 2 implementation)
  * Using the worker id itself as the file name (what the stage 2 implementation did at first; fixed the same day). If the id contains a path separator, the worker fails with an internal error while writing its classification (tried with pytest-xdist 3.8.0).
  * Removing the channel in a session-finish hook. After the run described above, the directory would remain.
  * Putting the channel under the temporary directory that pytest manages. pytest keeps the directories of earlier runs there, so it is not dedicated to the session, and it is unavailable in a run that disables the plugin that provides it.

## 3. Detecting session-scope teardown errors (excluded from the first release)

* Excluded from the first release on 2026-11-30. This reversed an earlier recorded decision (errors in the teardown of session-scoped fixtures, and worker crashes during that teardown, are left out of wave outcomes).
* Instead: teardown errors when a worker finishes count like any other teardown error (concept §5.1).
* Review findings to consult if it is reintroduced: split the teardown of a test that runs without a next item into two steps, the scopes below session and the session scope, and tell the errors of the two apart. This depends on one private pytest API (session._setupstate). A worker crash during teardown is told apart by a record left between the two steps (the channel files of item 2). The alternative of excluding every teardown error of the last test would miss errors in that test's own teardown.

## 4. Run-time checks of the execution rules (excluded from the first release)

* Excluded from the first release on 2026-11-30. This reversed an earlier recorded decision (check the execution rules during the run, and end the run when a violation is found).
* Instead: the plugin's own tests verify the execution rules. This also removes the risk that checking code misjudges a correct run and stops it.
* Checks to consider if it is reintroduced: no test of a later wave starts before the barrier of the earlier wave is reached; the tests of a group run in order and consecutively on one worker.
* One exception (2026-12-01): if the test a worker is about to run has a next item but its wave has no verdict, that test is reported as an error. This never happens in normal operation, so it cannot stop a run by mistake. Without it, a broken channel or an implementation error would end in a passing run with tests missing.

## 5. Handling of options, settings and other plugins (concept §7.1, concept §4)

* The rules are in architecture §1 (what is not detected), §2 (Classification) and §3 (Sequential run), and in the README.
* Rationale for where the ordering is applied: the very end of collection comes after every reordering done by other hook implementations (including `--ff` and `--nf`). So the wave order is not disturbed, and no option needs to be rejected with an error. Applying the ordering in modifyitems lets `--ff` break the wave order (2026-11-30; recheck with `python verify_order_hook.py`).
* Settings are read through pytest's configuration system (2026-12-01; this reversed the earlier decision not to support ini-style configuration files). They may be written in any configuration file that pytest reads. Since the first release has only three settings, they can be written in ini syntax, and pytest does the work of finding and reading the configuration file. Recheck with `python verify_interface.py` (run with pytest 9.1.1; pytest 9.2.0 was checked against its changelog, and the pytest-xdist names against the source of the development version).
* A run that uses no configuration is left alone (concept §4, opening paragraph; decided on 2026-12-01, reversing "treat a missing declaration as an error", which had been written earlier that day). A project that installs pytest-waves without using it needs no option. If any of the three settings, or any marker (`wave`, `wave_group`) on a selected test, is present, the rules apply, so a project that forgot a declaration gets the errors of concept §4.1 and §4.2. Even in a run that is left alone, requesting the plan runs no tests (concept §8.1). Recheck with `python verify_order_hook.py`.
  * Known cost: a project that has lost its whole configuration, because one configuration file shadows another, gets an error only in runs that select a test with a marker. In the runs that go through without an error, every selected test would belong to the default wave, so wave order and blocking are not involved. What is lost is the grouping: under pytest-xdist, a module is not kept on one worker.
  * Rules considered and rejected
    * Always on. Losing the configuration always causes an error, which is the safest. But a project that installs pytest-waves without using it would have to pass an option every time.
    * Checking only whether the configuration declares `waves`. A project that has lost its configuration would look like a project that does not use pytest-waves, even if its tests have markers, and would run without errors and without wave order.
    * Also looking at the markers of tests deselected with `-k` or `-m`. A project that has lost its configuration would get an error even when it deselects the tests with markers. But every test that runs in such a run would belong to the default wave anyway, so without the error only the grouping is lost. The gain was too small to include it.
  * Reversibility: if this rule were changed to "always on" after release, projects that do not use pytest-waves would break. A change in the opposite direction breaks nothing.
* When the plan is requested in a run that is turned off or left alone, a single line says so instead of a plan (2026-12-01, decided after the stage 1 implementation). The rule is in architecture §3 (Options).
  * Rationale: this reduces the known cost above. If a project that has lost its configuration passes `--waves-plan`, it can tell from the notice that the run uses no settings or markers, even in a run that goes through without an error.
  * Rejected alternative: printing nothing (what the stage 1 implementation did at first, as did the prototype conftest). Only pytest's summary that no tests ran is printed, and the output does not say why there is no plan.
* Not detected (2026-11-30, reversing an earlier decision)
  * `--dist` other than `load`, and the `xdist_group` marker: they simply have no effect (concept §6.2). The same applies to `--maxschedchunk`. No error or warning is issued.
  * `--tx` other than popen: workers on other machines are not supported (concept §7.4).
  * Other plugins (pytest-randomly, pytest-order, pytest-dependency, pytest-rerunfailures): compatibility is not guaranteed (concept §7.1). The earlier decision to merge groups along pytest-dependency dependencies within the same module and wave was also withdrawn. It contradicts the rule that pytest-waves "does not decide dependencies between tests" (concept §1.2).
* If any of this is reintroduced, consult this item in the previous version (2026-11-20).

## 6. Wording of the skip reason and location of the skip (concept §5.4)

* The rule is in architecture §2 (Wave state): the reason names the wave that caused the block.
* The location of the skip stays as it is (2026-12-01, decided after the stage 1 implementation). Blocked tests are reported as skipped at the place where the plugin calls `pytest.skip`. pytest's `-rs` folds skips with the same location and reason into one line, so blocked tests with the same reason appear as one line (verified by running with pytest 9.2.0).
* Rejected alternatives
  * Naming the immediately preceding wave. In a cascading block, a wave that did not fail would appear to be the cause.
  * Naming the first failed wave (fixed on 2026-12-01). If a wave with continue on failure failed first, a wave that did not cause the block would be named.
  * Reporting the skip at the location of the test (2026-12-01). This requires a private pytest argument (`_use_item_location` of the skip exception). The location would then differ for each test function, so `-rs` would print one line for each blocked test function (verified by running with pytest 9.2.0).

## 7. `needs` in the second release (roadmap)

* Because the first release is 1.0, the wave order (concept §2.1) and the propagation of blocks (concept §5.2) remain the default behavior throughout 1.x. `needs`, with which a wave names the waves it depends on, will be designed as an add-on that applies only to the waves it is specified for.

## 8. Wave store (excluded from the concept)

* Excluded from the concept on 2026-11-20. This reversed an earlier recorded decision on the store (values are published at the boundary; a write is committed only if the test that made it passes; writes with no order between them are conflicts).
* Instead: test authors pass values between waves through files or similar means, and the barrier guarantees the order (concept §7.2).
* Review findings to consult if it is reintroduced: a conflict is an error when the key is read (making it an error at write time would make which test fails in a parallel run depend on timing). Only values that can be represented as JSON are accepted. Writes are committed only when the final outcome is passed, and if a test is rerun, only the writes of the last attempt are committed. Sequential runs also publish at the barrier.

## 9. Verifying the assumptions

* The rules are in architecture §6. The functional tests that exercise the pytest-xdist behavior used as rationale are written in the first implementation stage.
* There are no tests that verify only the assumptions (2026-11-30, reversing an earlier decision). The functional tests are run whenever the version of a dependency is raised.
* The tests that exercise the assumptions are spread over implementation stages 2 to 5 (2026-12-01). The table of this split is in architecture §7. Stage 2 is the first to run in parallel, and each assumption is confirmed in the stage of the test that exercises it. "The first implementation stage" above is the wording from before the work was split into stages (2026-11-30).
* Assumptions exercised by the stage 2 tests (2026-12-01; pytest 9.2.0 and 9.1.1, pytest-xdist 3.8.0 and the development version 5467a24): when pytest-xdist creates the distributed session (at the very end of the configuration phase, and not at all if the distribution mode is off); that values put into the worker input reach the worker; that among a worker's end-of-collection hooks, the one from pytest-waves is called before the one from pytest-xdist; that the collection-finished hook is called before the collected tests reach the scheduler; and that a UsageError raised in that hook ends the run with exit code 4 without running any test. All behaved as read in the source. The source reading had missed one condition: pytest-xdist does not call the hook for a collection-finished event that arrives after it has begun to stop the run (3.6.1, 3.8.0 and the development version behave the same). The collected tests then do not reach the scheduler either, so no tests run. The resulting difference is recorded in item 11.
* The pytest-xdist development version (2026-11-17, #1402, unreleased) adds a group_names argument to the scheduler's add_node_collection and passes it positionally. When the next version is released, check the scheduler interface first.
* Read again in the source on 2026-12-01: where a worker waits for its next item, the order of a test's reports and its completion event, how a worker builds its configuration, when the worker restart limit is read, the calls the scheduler receives and where the collection-finished hook is called.
* The development version (2026-11-30) forwards a worker's usage errors to the controller and changes how the session-finish hook is wrapped. Because of the latter, an exception in a worker's session-finish hook arrives as a worker crash (item 10).
* There is no layer that wraps the integration points with pytest-xdist (2026-12-01). The integration points are only the scheduler interface and a few hooks, so even with a wrapper, a change in pytest-xdist would require fixing the same places.

## 10. Continuing the run after a worker crash (excluded from the first release)

* Excluded from the first release on 2026-11-30. This reversed an earlier concept (reassign groups that have not started to other workers, report the remaining tests of started groups as errors and keep running the other groups of the same wave).
* Instead: a worker crash ends the run (concept §5.5).
* Known cost: even if the crash happens in a wave with continue on failure, later waves do not run. pytest-timeout's thread method ends the process on a timeout, so on Windows, where the signal method is not available, a single timeout ends the run.
* Review findings to consult if it is reintroduced: a group counts as started "if its run verdict has been sent and the completion event of the worker's previous test has arrived". Groups being reassigned are not sent to parked workers either (deadlock). There is also a middle ground: instead of reassigning, close only the unfinished tests as failures and errors, then continue. The detailed rules are in item 1 of the previous version (2026-11-20) and in the worker crash section of the previous version of the concept document.
* A worker with no pending items that goes down with an error also makes the run fail (2026-12-01). pytest-xdist reports no failure when there is no crash item, and with a restart limit of 0 it ends the run. Left as it is, the run would end with exit code 0 without running the later waves. Instead of changing the exit code directly, a failed collection report is issued for that worker, so that pytest still determines the exit code (concept §9, principle 7).
* If a parked worker dies, the waiting test is not returned as the crash item; an error is reported for the worker instead (2026-12-01; the same day, this reversed the decision not to single out the waiting test even though it would be reported as failed). A test that never ran is not left as a failure (concept §5.4, §5.5). Because of the error report above, the run still fails. Before that report existed, not returning the waiting test would have ended the run without any failure.

## 11. Details not in the concept document (concept §4.1, §4.2, §4.3)

* The rules are in architecture §2 (Classification) and the README. Eight details had to be decided separately because the concept document does not define them (2026-11-30; the last four on 2026-12-01): overlapping assignments, parametrized tests when grouping by function, functions outside a class when grouping by class, where a parallel run reports configuration errors, the form of the markers, wave names used in settings, wave names declared twice and nested classes when grouping by class.
* The last two came out of the stage 1 implementation (2026-12-01). At first they were left undecided and documented as the code behaved; they were decided the same day.
  * Declaring the same wave name twice in `waves` is a configuration error. Since "the declared order is the run order" (concept §4.1), a name can have only one position. Picking one of the two positions would be a silent guess.
  * With `by="class"`, the tests of a nested class are grouped by the class that directly contains them. This is what the code did, and it stays. It is the same unit that pytest-xdist's `--dist loadscope` groups by (confirmed in the pytest-xdist 3.8.0 source and by running it). A test author who wants the outer class to be one group gives the outer class a group by name.
* What happens when a worker raises a configuration error itself in a parallel run was tried out (2026-12-01, stage 2 implementation). The controller of pytest-xdist 3.8.0 sees only that the worker has finished, and once all workers have finished, the run ends with an internal error (exit code 3). The controller of the development version (5467a24) reports the worker's error once and ends with exit code 4. As long as 3.8.0 is supported, the path through the channel is needed.
* One question that came up in the stage 2 implementation (2026-12-01) was decided on 2026-12-02: a run that has both collection errors and configuration errors and is stopped with `-x` or `--maxfail`. A sequential run reports the configuration error and ends with exit code 4. In a parallel run, pytest stops at the collection error (exit code 2) and the configuration error is not reported, because pytest-xdist does not call the collection-finished hook once it has begun to stop the run (item 9). Both runs end as failed without running any test, and without `-x` both end with the configuration error (tried with pytest-xdist 3.8.0 and the development version). Until the decision, this was documented as the code behaves. The decision keeps this behavior as a known difference.
* Rejected alternatives
  * In a parallel run, having the controller check the workers' classification against the declaration (fixed on 2026-12-01). The workers classify anyway in order to apply the ordering, so the same rules would be written in two places.
  * Treating a malformed `wave_group` as absent and grouping by module. Tests meant to be grouped under one name could silently run in parallel.
  * Not checking the wave names used in settings. A wrong wave name in `waves_continue_on_failure` would only show up when a failure blocks a later wave.
  * Counting a wave name declared twice only once, at its first position, without an error (what the stage 1 implementation did at first; fixed on 2026-12-01). If the declaration meant the later position, the waves would run in an unintended order.
  * Grouping the tests of a nested class by the outermost class (2026-12-01). The unit would differ from that of `--dist loadscope`. A way to make the outer class one group already exists: naming the group.
  * Making the two execution modes consistent when a run with collection errors and configuration errors is stopped (2026-12-02): either the sequential run gives the stop priority, or the controller reads the channel somewhere other than the collection-finished hook. Both runs already fail without running any test, and without the stop they end the same way.

## 12. Package and plugin names

* Decided on 2026-12-01: the distribution name is `pytest-waves`, the import name is `pytest_waves` (`src/pytest_waves/`), and the name registered with pytest is `waves`. Tests live in `tests/`.
* The criterion was the more common practice. The official pytest plugin template (pytest-dev/cookiecutter-pytest-plugin) has this shape. The repositories of 15 widely used plugins were examined on 2026-12-01. All 15 import names start with `pytest_`. Ten register a short name without a prefix. Ten keep their tests in `tests`, two in `testing` and three in top-level files.
  * Examined: pytest-asyncio, pytest-bdd, pytest-benchmark, pytest-cov, pytest-django, pytest-env, pytest-forked, pytest-html, pytest-mock, pytest-order, pytest-randomly, pytest-repeat, pytest-rerunfailures, pytest-sugar, pytest-timeout.
* Because the registered name is `waves`, pytest's `-p no:waves` disables the plugin, while `-p no:pytest_waves` does not work (verified with pytest 9.1.1). In a project that uses the plugin, the way to turn it off is `--no-waves` (item 5).
* Rejected alternatives
  * An import name without a prefix, `waves`, as pytest-xdist does. In a project with a top-level module or package named `waves`, the plugin would be disabled or fail with an import error (verified with pytest 9.1.1). When it is disabled, a run without `--strict-markers` issues only one warning and passes. `waves` and `waves-workflows` on PyPI also import as `waves`.
  * Registering the plugin as `pytest_waves`. Both `-p no:waves` and `-p no:pytest_waves` would work, but this is the less common choice (5 of 15).
  * Keeping the tests in `testing/`, as pytest-xdist does.
