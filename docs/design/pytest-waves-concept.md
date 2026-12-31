# pytest-waves concept

## 1. Overview

### 1.1 Purpose

pytest-waves is a pytest plugin that organizes tests into logical execution units called waves and groups. It guarantees the order between waves while supporting parallel execution at the group level.

Parallel test execution usually distributes individual tests to workers. Some test environments, however, need more control: they need to bundle several tests into one execution unit and to move on to the next stage only after every test of the current stage has finished.

pytest-waves meets this need.

Its core goals are:

* Tests are divided into waves, which are sequential stages of execution.
* A wave can be divided into subwaves, which are sequential stages within it (§2.1).
* Within each wave, tests are bundled into groups.
* The tests of a group run one at a time, in order.
* Different groups of the same wave, in a divided wave of the same subwave, may run in parallel.
* The next wave starts only after every group of the previous wave has finished.
* The same execution rules hold with plain pytest and with pytest-xdist.

### 1.2 Intended use

pytest-waves is designed for situations such as these:

* Running tests in several stages
* Running independent sets of tests in parallel within each stage
* Moving on to the next stage only after particular sets of tests have finished
* Managing the execution order of tests and the scope of parallel execution explicitly

pytest-waves does not interpret the business meaning of tests and does not decide dependencies between tests. Test authors decide which wave and group each test belongs to, and which groups stop at their first failure (§5.6).

### 1.3 Conventions

* Plain statements of what pytest-waves does or does not do are rules that pytest-waves follows.
* "May" means that something is permitted. It does not guarantee that it happens.

## 2. Core concepts

The execution model of pytest-waves is built around three concepts: the wave, the group and the barrier.

### 2.1 Wave

A wave is a stage in the ordered sequence of a test run.

The names and the order of the waves are declared in one place, and the declared order is the run order (§4.1). A wave does not start before the previous wave has finished.

The wave is the top-level logical unit: waves structure the whole test run into stages.

A wave can be divided into subwaves, for a stage that itself consists of several steps. The subwaves of a wave are declared with it, in their run order (§4.1), and each test of a divided wave belongs to one of them (§4.2). There are only these two levels: a subwave is not divided any further.

What this document says of waves holds for the subwaves of a wave as well, in their order within the wave, unless it says otherwise. So a subwave does not start before the previous one has finished, and groups of two subwaves never run in parallel.

### 2.2 Group

A group is an execution unit that bundles tests within a single wave, in a divided wave within a single subwave.

The core rules for groups are:

* A group belongs to exactly one wave, in a divided wave to exactly one of its subwaves.
* The tests of a group run one at a time, in order. Under pytest-xdist, one worker runs all the tests of the group consecutively.
* Different groups of the same wave, in a divided wave of the same subwave, may run in parallel.
* A group is complete when every one of its tests has its final outcome. A test that runs gets its final outcome only after its teardown has finished.

A group is not just a way of categorizing tests; it is the unit that determines the execution order and the scope of parallel execution. A group defines the execution order, not dependencies between its tests. By default, the later tests of a group still run when an earlier test of the same group fails (§5.2); a test author may have a group stop at its first failure instead (§5.6).

### 2.3 Barrier

A barrier is the synchronization point that marks the end of a wave. A divided wave has a barrier after each of its subwaves, and the one after the last subwave marks the end of the wave as well.

The barrier is reached when every group of the current wave is complete. Once it is reached, the next wave is started or blocked, depending on the outcome of the wave (§5.1) and the failure policy (§5).

The barrier only marks that a wave has finished. Starting the next wave requires both that the barrier is reached and that the failure policy lets the run proceed.

Under pytest-xdist, the barrier is enforced by parking (§6.3).

The purpose of the barrier is to guarantee the completion of the current stage as a whole, not of individual tests.

## 3. Basic execution model

pytest-waves runs tests as follows:

* Waves run in the declared order.
* Within a wave, in a divided wave within a subwave, several groups may run in parallel.
* Within a group, tests run one at a time, in order.
* When every group of the current wave is complete, the barrier is reached, and the next wave is started or blocked according to the outcome of the wave and the failure policy.

The overall flow looks like this:

**Wave 1**

* Group A: test A1 → test A2 → test A3
* Group B: test B1 → test B2
* Group C: test C1 → test C2

Groups A, B and C may run in parallel with each other, but the tests within each group run one at a time, in order.

**Barrier**

Wave 2 does not start until every group of wave 1 is complete. Once the barrier is reached, wave 2 is started or blocked, depending on the outcome of wave 1 and the failure policy (§5).

**Wave 2**

* Group D: test D1 → test D2
* Group E: test E1 → test E2

Wave 2 runs by the same rules. If a wave is divided, each of its subwaves has the structure that a wave has here, and a barrier stands between one subwave and the next.

This structure combines control over the order of tests with parallel execution.

## 4. Configuration rules

pytest-waves leaves a run alone if the configuration contains none of its settings and none of the selected tests is assigned a wave or a group. This is the same as turning pytest-waves off (§8.3). Runs in projects that do not use pytest-waves fall into this case. The settings are the declaration of waves (§4.1), the declaration of a default wave (§4.2) and the designation of waves that continue on failure (§5.3). If even one setting or assignment is present, all the rules of §4 apply, unless pytest-waves is turned off (§8.3).

### 4.1 Declaring waves

The names and the order of the waves are declared in one place, and the declared order is the run order. A divided wave is declared there together with its subwaves, in their run order.

A subwave is named by its wave and a name of its own, with a "/" between them, as in `web/login`. So that such a name has one meaning, neither a divided wave nor a subwave has a "/" in its own name, and beside a divided wave `web` no other wave has a name that begins with `web/`. A wave that is not divided may otherwise have a "/" in its name, and it is an ordinary wave. A wave is declared only once, divided or not, and so is a subwave within its wave. A declaration that breaks one of these rules, or that divides a subwave, is a configuration error, reported during collection.

Assigning a test to a wave name that has not been declared is a configuration error, reported during collection.

### 4.2 Assigning waves

Test authors assign each test to a wave, in a divided wave to one of its subwaves.

A test without an assigned wave belongs to the default wave, if one is declared. If no default wave is declared, leaving a test without an assigned wave is a configuration error, reported during collection.

Tests without an assigned wave are never given an implicit position. If they were placed first, they would run without any preceding stage; if they were placed last, a failure in an earlier wave would block them as well. Either way risks going against the test author's intent.

Nor is a test given an implicit position among the subwaves of a divided wave. Assigning a test to the divided wave itself, or declaring a divided wave as the default wave, is a configuration error, reported during collection, that names the subwaves. A subwave may be the default wave.

### 4.3 Forming groups

Groups bundle tests into execution units. Test authors may form groups:

* By module (the default)
* By class
* By function
* By name, as an explicitly named group

Tests without an assigned group are grouped by module. The tests of one module that belong to the same wave form one group, so even under pytest-xdist they run consecutively on one worker, in the order pytest determined. The execution order within the module is therefore preserved, and those tests share module-scoped fixtures just as they would in a plain pytest run. This is why grouping by module is the default. It does not, however, guarantee that every fixture is shared, or that anything is shared between pytest-xdist workers (§7.2). Splitting groups more finely is an explicit choice of the test author.

Some tests are not collected from a module. Another plugin may collect them from a file with a collector of its own that is not a module, such as a linter's check of a module or the tests of a non-Python file, and a hook may add a test that no file holds. Such tests are grouped by their file: the tests of one file that belong to the same wave form one group, which runs consecutively on one worker, in the order pytest determined, as the tests of a module do. A test that no file holds is grouped in the same way, by the path that its node id names, so the tests that a hook adds directly under the session form one such group in each wave, unless the hook gives their node ids paths of their own. The group of a file is not that of the module with the same path, since such tests have no part in the order within the module or in its module-scoped fixtures, for which a module is grouped. Grouping such a test by module or by class groups it by its file. Unless its plugin or a hook assigns it a wave, it belongs to the default wave, like any test without an assigned wave (§4.2).

A group is identified by its wave, its kind and its key. The kind says how the group is formed: by module, by class, by function, by name or by file; the key is the module, the class, the function, the given name or the file, or, for a test that no file holds, the path that its node id names. The same key in different waves, or with another kind, identifies different groups: a group named like a module is not the group of that module, and the group of a file is not that of the module with the same path. In a divided wave, the wave of a group is its subwave, so the tests of one module in two subwaves form two groups, as those in two waves do.

Forming groups determines the execution order, the scope of parallel execution and how far the stop of a group reaches: a test author may have a group stop at its first failure, except a group formed by function (§5.6), and may have a group formed by module or by class be selected only whole (§8.2). It does not automatically provide data sharing between tests or resource management. Belonging to the same group does not by itself guarantee that fixture instances or test data are shared.

## 5. Failure handling

### 5.1 Wave outcomes

A wave has one of the following three outcomes. Blocked follows from the outcomes of earlier waves; failed and passed are decided once, when the wave's barrier is reached. Once decided, an outcome does not change.

* Blocked: the wave did not run because of an earlier wave (§5.2).
* Failed: the wave ran, and at least one of its tests counts as a failure.
* Passed: the wave ran, and none of its tests counts as a failure. A wave with no selected tests also passes, unless it is blocked.

The tests that count as failures are those whose final outcome is failed or error, including errors in setup and teardown. Skipped tests and expected failures (xfailed) do not count as failures.

A divided wave is blocked if an earlier wave blocks it. Otherwise its outcome is decided once as well, at the barrier after its last subwave: failed if one of its subwaves failed or if one of its tests counts as a failure by then, passed otherwise.

### 5.2 Default policy

If the previous wave passed, the next wave starts. If the previous wave failed, the next wave starts only if continue on failure is enabled for the failed wave (§5.3); otherwise the next wave is blocked. If the previous wave was blocked, the next wave is blocked too. A block therefore extends to every later wave.

In a divided wave, the policy holds level by level. A failed subwave blocks the subwaves after it in its own wave, and that block ends with the wave: whether the next wave starts depends on the outcome of the divided wave as a whole (§5.1). When an earlier wave blocks a divided wave, all its subwaves are blocked.

This policy prevents a later stage from running when an earlier stage did not complete normally.

A failure does not stop the current wave, in a divided wave the current subwave; it runs to the end. The other groups in it keep running, and so do the remaining tests of the same group, unless the group stops at its first failure (§5.6). If a wave stopped as soon as a test failed, which groups had run would depend on timing, and sequential and parallel runs would give different results (§6.4).

To stop the whole run at the first failure, use pytest's `-x` or `--maxfail`. Tests that then do not run are handled as described in §5.4.

A failed test is reported as an ordinary pytest failure.

### 5.3 Continue on failure

Test authors may enable continue on failure for individual waves. When a wave with continue on failure fails, the next wave still starts.

In a divided wave, continue on failure is enabled for the wave and for each of its subwaves separately, and each acts on its own level only. Enabled for the wave, it lets the next wave start; within the wave, the subwaves after a failed one stay blocked. Enabled for a subwave, it lets the next subwave start; the wave has failed all the same. Enabled for the last subwave of a wave but not for the wave, it would have no effect where another wave follows, so there it is a configuration error, reported during collection.

Continue on failure only decides whether the next wave proceeds; it does not turn the failure into a success:

* Failed tests stay failed.
* pytest's exit code reflects the failure.
* It has no effect on a blocked wave. A blocked wave did not run, so the waves after it are blocked too.

To treat a failure as an expected outcome, use pytest's xfail.

### 5.4 Tests that do not run

Tests that do not run are still reported. The report keeps the test's original node id and states why the test did not run, in the reason of the skip and in a form that tools can read (§7.1).

* A test blocked by the failure policy is reported as skipped. The failure that caused the block has already made the exit code a failure, and reporting blocked tests as errors would bury that single cause under many errors.
* A test that does not run because its group stopped at its first failure (§5.6) is reported as skipped as well, for the same reason. The reason given for the skip names the test that failed.
* Tests that do not run because pytest itself stopped the run (`-x`, `--maxfail`, a user interrupt), because a worker crashed (§5.5) or because a configuration error ended the run while tests ran (§7.1) are not reported, just as in plain pytest, unlike the tests that a block or a stopped group keeps from running.
* When collection has errors, no test runs, in both execution modes (§6.4) and also when pytest is told to continue after collection errors (`--continue-on-collection-errors`). The wave of a test that failed to collect cannot be known, so neither the outcome of its wave nor whether the waves after it may start could be decided. pytest-waves stops the run as pytest stops a run with collection errors, and the tests that do not run are not reported. A configuration error (§4, §5.3, §5.6, §7.1, §8.2) and, under pytest-xdist, workers that collected different lists of tests (§6.2) end the run with their own error instead, except a partial selection (§8.2), which is not judged when the collection did not complete, and a change of the tests after the collection or another order of the tests than that of their waves (§7.1), which are looked for only in a run that the collection errors do not stop. With `--continue-on-collection-errors`, pytest-waves does not stop `--collect-only`, which lists the tests without running them, or the printing of the plan (§8.1); without the option, pytest stops them as it stops any run with collection errors. A test module that skips itself during collection is not a collection error.

Apart from these last two cases, every selected test has exactly one final outcome. This makes it possible to tell, in test results and reports, the tests that ran from the tests that did not.

### 5.5 Worker crashes

If a worker crashes under pytest-xdist, the test that was running is reported as failed and the run ends. Tests that did not run are not reported (§5.4). A test that a stopped group skips (§5.6) does not count as running, like a test of a blocked wave (§5.1): if its worker crashes while pytest handles it, an error is reported for the worker, and the test is not reported as failed. Continuing the run after a crash is not covered in the first release.

### 5.6 Stopping a group

Test authors may have a group stop at its first failure. Once a test of such a group counts as a failure (§5.1), the remaining tests of the group do not run; they are reported as skipped, and the reason names the test that failed (§5.4).

The stop reaches only its own group, and the other groups of the wave, in a divided wave of the subwave, keep running. A group is identified by its wave, its kind and its key (§4.3), so the stop never reaches a group with the same key in another wave or subwave, or a group of another kind with the same key. Nor does the stop change the failure policy (§5.2, §5.3): the wave fails as described in §5.1, and the next wave is started or blocked as before.

Stopping a group is the group's counterpart of continue on failure for a wave (§5.3): the test author chooses what a failure of one test does to the rest of its group. It does not make pytest-waves decide dependencies between tests (§7.4). The tests of a group run one at a time, in order, in one process (§2.2, §6.2), so which tests a stop skips depends only on the earlier tests of the same group, and it is the same in sequential and parallel runs (§6.4).

The stop follows the selected tests of the group in the order in which they run (§8.2). A test that is not selected cannot stop the group, and pytest options that change the order of the tests within a group change which tests a failure stops.

All selected tests of a group must agree on whether the group stops; otherwise it is a configuration error, reported during collection. A group formed by function (§4.3) cannot stop: without parametrization it holds a single test, which leaves nothing to stop, and the parametrized cases of a function are separate cases. Asking for it is a configuration error as well.

## 6. Execution modes

pytest-waves supports sequential runs with plain pytest and parallel runs with pytest-xdist.

### 6.1 Sequential runs

With plain pytest, waves run in the declared order, and the groups of each wave run one at a time.

Nothing runs in parallel, but the execution rules for waves, groups and barriers are the same, and so is the failure policy.

This allows the same test layout to be used for debugging in an IDE and in environments that do not need parallel execution.

### 6.2 Parallel runs

Under pytest-xdist, pytest-waves takes over the distribution of tests and spreads different groups across several workers. Where another plugin or a hook distributes them in its place, the run ends with a configuration error (§7.1).

Each worker runs, one at a time and in order, the tests of the groups assigned to it.

While pytest-waves handles distribution, pytest-xdist's distribution modes (`--dist`) and the `xdist_group` marker have no effect. A pytest-waves group is an execution unit within a wave, whereas `xdist_group` labels tests that pytest-xdist's `loadgroup` mode sends to the same worker. They are different concepts.

pytest-xdist workers each collect the tests themselves. pytest-waves checks that all workers collected the same list of tests; if they did not, it runs no tests and reports an error.

Wave transitions are controlled by the barrier and the failure policy, and the barrier is enforced by parking (§6.3).

### 6.3 Parking

Under pytest-xdist, a worker that has more tests to run does not run its current test until it has received the next one. This is because pytest decides which fixtures to tear down at the end of a test by looking at the next test. After the last test of a wave, however, the next test belongs to a later wave, which cannot start yet. pytest-waves solves this with parking:

* When a worker has no more groups to take in the current wave, the first test of a group in a later wave that cannot start yet is assigned to it in advance. On that worker, this test becomes the next test to run after the last test of the current wave.
* The worker finishes that last test, including its teardown, and then waits instead of running the test assigned in advance.
* The waiting test runs when the wave of its group starts. If that wave is blocked, the test does not run and is reported as skipped (§5.2, §5.4).
* If the run ends before that wave starts, the waiting test does not run (§5.4, §5.5).
* Parking uses real test items; no dummy tests or barrier tests are added.
* Time spent waiting does not count toward the duration or the timeout of any test.

The barrier is the synchronization point that marks the end of a wave; parking is how that point is enforced under pytest-xdist. A worker parks on a later subwave of the current wave as it does on a later wave. Sequential runs do not need parking.

### 6.4 Consistent execution rules

Sequential and parallel runs work differently but satisfy the same ordering constraints:

* Waves start in the declared order, and no test of a later wave starts before the barrier of the earlier wave is reached.
* The tests of a group run one at a time, in the order pytest determined.
* Within a wave, in a divided wave within a subwave, neither the order in which groups start nor the order in which they finish is guaranteed.

Given the same test outcomes, the wave outcomes, the extent of blocking, the tests that a stopped group skips and what the reports say about the waves, the groups and the skips of the tests (§7.1) do not depend on the execution mode either, and a run with collection errors runs no test in either mode (§5.4). In other words, waves and groups mean the same thing in every execution environment.

## 7. Relationship to pytest and scope of responsibility

### 7.1 Compatibility with pytest

pytest-waves keeps pytest's test identification and its standard result reporting:

* The node ids of existing tests are preserved.
* Passed, failed, error and skipped outcomes are reflected in pytest's results.
* pytest's usual reporting and result gathering are kept.
* The reporting hooks and result formats that other pytest plugins use are not changed.

pytest-waves tells tests and groups apart by the node ids that pytest gives them. pytest can give two files the same node id, as it does for some files outside its root directory. The tests of such files cannot be run in waves, so in a run that pytest-waves takes part in (§4, §8.3), two files with the same node id are a configuration error, reported during collection. Two selected tests with the same node id in different groups, waves or subwaves are a configuration error as well, since pytest-waves could not tell which of the two a result belongs to. After pytest-waves has put the tests in order at the end of the collection, a hook can still add a test to the run, give a test a node id that no test of its group has, or put it in a place that is not its group's. Then the wave of a test may not be known, or the waves and groups may no longer run in their order. So the run ends with a configuration error when a hook adds a test or puts one in such a place before the first test starts, or gives one such a node id before the run loop begins (a wrapper or a tryfirst hook of `pytest_runtestloop` can still come before that). A new test that a hook adds to the run only later is the same error when it starts, and the run ends before it. A node id that changes later is no configuration error, since pytest-waves knows the test by then whatever its node id is. In a sequential run, a plugin can also start the tests in an order of its own. Then the waves do not hold, so the run ends with a configuration error at the first test that shows it: one that starts while a test of an earlier wave or subwave has not run yet, or after a test of a later one. A test that has run may start again, and one that has been taken out of the run before it started is not waited for. In a parallel run pytest-waves hands out the tests itself. Where another plugin or a hook has pytest-xdist hand them out in a way of its own instead, the waves do not hold either, so the run ends with a configuration error before any test runs. Where a plugin collects tests while the tests run, their order is that of the plugin.

In a run that pytest-waves takes part in (§4, §8.3), the reports of each test also carry the wave and the group of the test, and the report of a test that pytest-waves skips (§5.4) says why it skips the test, so that tools need not read the reason. For a test in a divided wave, the wave is its subwave. Where a failed subwave blocks the subwaves after it, the cause is that subwave, the first that does not continue on failure. Where a failed wave blocks the waves after it, and their subwaves, the cause is that wave, a divided one as a whole (§5.2). This is added to the reports, and nothing that exists in them changes: result formats built from chosen parts of a report, such as JUnit XML, stay as they are, and those that write every part of a report, such as the log of pytest-reportlog, write the addition as well.

Beyond this, compatibility with other options or plugins is not guaranteed.

### 7.2 Fixtures and data sharing

pytest-waves controls the execution order of tests and the units of parallel execution.

It makes no separate guarantees about the lifecycle of fixture instances or about data sharing between tests. Fixtures are created and torn down by the rules of pytest and pytest-xdist, and pytest-waves does not tear them down at the boundaries of waves or subwaves. Such a boundary is therefore not a fixture lifecycle boundary. If a test and the next test to run belong to the same class, module or package, fixtures of that scope are not torn down, even across a barrier. Under pytest-xdist, a test assigned in advance by parking also counts as the next test to run (§6.3).

In particular, under pytest-xdist even session-scoped fixtures exist separately in each worker process. The same holds for plugins that keep their state in the test process, such as pytest-dependency: in a parallel run they see only the tests of their own worker, and only the tests of one group are certain to run on the same worker (§2.2).

If groups are split finely, or the tests of one class, module or package are split across several waves or subwaves, fixture instances and teardown timing are not guaranteed to match a plain pytest run. Test authors therefore must not rely on fixtures being shared, or on fixtures being torn down at a particular wave boundary.

If tests need to share data or resources, test authors manage this themselves with external storage, files, a database or dedicated fixtures. The only thing the barrier guarantees is the execution order: a later wave starts after the earlier wave has finished. Storing and sharing data is up to the test author.

### 7.3 Exclusive resources

For tests that cannot use the same external resource at the same time, test authors prevent concurrent execution by putting the tests in the same group or in different waves or subwaves. Even across waves, a resource held by a fixture stays held until that fixture is torn down (§7.2).

This exclusivity holds only within a single pytest run. pytest-waves does not control resource use by tests that run in a separate pytest process or on another machine.

### 7.4 Scope

pytest-waves controls execution within a single pytest session.

The following are not the responsibility of pytest-waves:

* Synchronization between pytest sessions
* Control of distributed execution across machines
* Sharing data and state between tests
* Deciding dependencies between tests and skipping tests accordingly
* Retry and timeout policies for tests
* Automatic recovery and rerunning of failed tests
* Creating and cleaning up external resources

These remain the responsibility of pytest itself, of other plugins and of the test environment.

Stopping a group at its first failure (§5.6) does not decide a dependency between tests: the test author chooses which groups stop, and a stop keeps only the remaining tests of its own group from running. Dependencies between individual tests, or between groups, stay outside pytest-waves.

## 8. Inspecting and controlling the run

### 8.1 The plan

pytest-waves provides a way to print the plan of waves and groups without running any test. This lets test authors review the intended test layout and execution order in advance. When the plan is requested, no test runs, even when pytest-waves is turned off (§8.3) or leaves the run alone (§4).

The plan shows:

* The waves in run order, a divided wave with all its subwaves under it, and for each wave and each subwave whether continue on failure is enabled
* The groups of each wave or subwave, whether each group stops at its first failure (§5.6) and whether it may be selected only whole (§8.2), and the tests of each group

### 8.2 Partial runs

pytest's test selection (`-k`, `-m`, node ids and so on) may be used to run only some of the tests. The wave order and the failure policy still apply, and the stop of a group follows its selected tests (§5.6). A wave or a subwave with no selected tests counts as passed unless it is blocked (§5.1).

Test authors may have a group formed by module or by class be selected only whole. A selection that includes some of its tests but not all of them is then a configuration error, reported during collection, whatever made the selection; the error names the group, tests left out and how to run the whole group. A selection that leaves out the whole group is not an error. A group may both stop at its first failure and be selected only whole. Asking for it on a group formed by name, by function or by file is a configuration error as well: the other modules of a named group may not be collected at all, so its partial selection could not be seen, and a group formed by function holds a single test or separate parametrized cases (§5.6).

All tests of such a group must agree on it, those that are not selected included; otherwise a test whose own assignment does not ask for it could be selected and run alone. To know the tests of such a group, pytest-waves looks at the tests that are not selected in the module or the class of a selected test where a group of that test's kind, formed by module or by class, asks to be selected only whole, whatever its wave: the wave of a test that is not selected may not be known before its class is collected. There every error of their own assignments counts as well, and so does their agreement on being selected only whole, but not their agreement on whether a group stops, which follows the selected tests (§5.6). It judges a selection only on a whole collection: when the collection is cut short, or collection errors reach the limit on failures that the user set (`-x`, `--maxfail`), the run ends as pytest ends it unless another configuration error ends it, and no test runs (§5.4).

### 8.3 Turning pytest-waves off

Users may turn off the run control of pytest-waves.

When it is turned off, pytest-waves does not intervene in the order or the distribution of tests and leaves them to pytest's usual behavior. The rules of §4, wave order, barriers, the failure policy, the stop of groups, the selection of groups only whole (§8.2) and the stop of a run with collection errors (§5.4) do not apply, and the reports carry nothing of pytest-waves (§7.1).

This is for running tests regardless of their wave layout, or for finding out whether a problem comes from pytest-waves.

## 9. Core principles

pytest-waves is built on the following principles:

1. A simple execution model: test execution is organized around waves, groups and barriers, and a wave can be divided into subwaves.
2. A clear execution order: waves, and the subwaves of a wave, proceed in the declared order, and the tests of a group run one at a time, in order.
3. Limited parallelism: only different groups of the same wave, in a divided wave of the same subwave, are candidates for parallel execution.
4. Explicit stage transitions: the next wave or subwave starts only when every group of the current one is complete and the failure policy lets the run proceed.
5. Safe worker waiting: parking assigns a real test in advance and makes it wait until the wave or subwave it belongs to starts or is blocked.
6. Consistent execution rules: sequential runs and parallel runs with pytest-xdist follow the same execution rules.
7. Preserved failures: even when the next wave proceeds, test outcomes and the exit code are not changed.
8. Complete outcomes: except when the run is cut short, every selected test has exactly one final outcome.
9. Respect for pytest: test identification and result reporting stay as they are; the reports only gain the waves and groups of the tests and the causes of skips (§7.1).
10. Clear boundaries of responsibility: data sharing between tests, management of external resources, retries and timeouts are outside pytest-waves.

The value of pytest-waves does not lie in offering elaborate execution policies.

Its aim is to provide a simple, consistent model: tests organized into waves and groups, sequential execution within a group, parallel execution across groups and synchronization between waves.
