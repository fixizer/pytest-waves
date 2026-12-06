# Review of candidate additions to the pytest-waves architecture

2026-12-01. This review examined whether the settled architecture document (pytest-waves-architecture.md) needs additions. It examined four candidate additions and other omissions. The candidates were reviewed with the aim of breaking them rather than accepting them, and they were classified into the four categories of the review request (needed, conditionally needed, verify during implementation, not needed). The architecture document was not changed during the review. What was decided and adopted is in §8.

## 1. Method and limitations

* Each "verified from source" statement in the architecture document was checked against the source of pytest-xdist 3.8.0 (tag v3.8.0) and of the development version (commit 5467a24, 2026-11-30). The source of the execnet development version (commit 8834244) and of the installed pytest 9.1.1 was also read.
* [source] marks what was confirmed by reading the source, and [run] marks what was confirmed by running it. [run] covers only pytest and pluggy in sequential runs (§7).
* Parallel runs could not be tried. The environment of the review had no pytest-xdist, and package installation was blocked. Loading the downloaded source directly to run it hit the same restriction. All judgments about parallel runs are based on the source and have to be confirmed again by the functional tests during implementation (open item 9).

## 2. Conclusions

| Candidate | Category | Summary |
| --- | --- | --- |
| Channel protocol and data lifecycle | Not needed | No protocol abstraction or identification rules are needed. Cleanup and file names are to be verified during implementation. One point, how to interpret a missing verdict, is conditionally needed |
| Distinguishing worker states and the parking state | Not needed | The values follow from records the scheduler already keeps |
| Consistency between worker crashes and stops | Needed | The rules have two gaps |
| Managing pytest-xdist compatibility | Verify during implementation | The version range and CI are decided in the release preparation. No adapter layer is needed |
| Other omissions | Needed | The meaning of one scheduler attribute is missing |

Three things have to go into the architecture document before implementation (two from §3.3 and one from §4). Each is a single sentence, and no component or module is added.

## 3. Review of each candidate

### 3.1 Channel protocol and data lifecycle: not needed

* Risks in the current design
  * There is no synchronization requirement. The channel files carry only values, and their order is determined by the order of pytest-xdist's commands. A worker sends the collection-finished event after writing its classification, and the controller sends the items of a wave after writing its verdict [source]. Nothing waits for a file or locks it.
  * Identification: classifications can be told apart by worker id, and verdicts by wave. Wave names, however, are strings that users write. Used as file names, they break when they contain a path separator, and names that differ only in case become the same file on Windows.
  * Cleanup: the document does not say who removes the directory. If nobody does, every run leaves behind as many classification files as there are workers.
  * First wave: the document says only that verdicts are written at the barrier, so there is no point at which the verdict for the first wave is written. It has to be written before assignment starts. This would show up immediately during implementation.
  * Missing verdict: the worker does not run the test and does not report it (architecture §3). That is the right interpretation for a parked test released by the shutdown command. But a broken channel, or a scheduler that sends an item before the verdict, takes the same path. The run then ends with exit code 0 with tests missing [run: a sequential run that skips the runtest protocol].
* Case for adding it
  * There is no basis for a protocol abstraction or identification rules. Two kinds of values are carried, each written once.
  * There is a basis for handling a missing verdict. In normal operation, the only tests without a verdict are those released by the shutdown command, and the worker then receives no next item [source]. A test that has a next item but no verdict indicates a malfunction. The two cases can be told apart in the worker without adding a protocol.
* If nothing is added: a channel failure or an implementation error shows up not as a failure but as "a passing run with tests missing". In a correct implementation, the channel rarely breaks (same machine, files written once).
* Recommendations
  * Do not add a protocol abstraction or identification rules.
  * Verify during implementation: name the files by the declaration index of the wave, not by its name. Remove the channel directory after all workers have exited. Each needs one line in the list of functional tests.
  * Conditionally needed (decision 1): if there is a next item but no verdict, report the test as an error. This never triggers in normal operation, so it cannot stop a run by mistake. In that respect it differs from the run-time checks of the execution rules that were excluded from the first release (open item 4), but it is an exception to the decision not to check anything during the run, so it needs a decision.
* Document changes: one sentence in architecture §3 (Parallel run), only if decision 1 is accepted. The gap about the verdict for the first wave is closed when another sentence is changed anyway.

### 3.2 Distinguishing worker states and the parking state: not needed

* Risks in the current design: none. The running, parking and finished states follow from what the scheduler already has: the items sent to the worker, whether the wave of the first of them has started and whether the shutdown command has been sent. pytest-xdist's built-in schedulers also use only each worker's pending items and the shutdown flag of the worker object [source].
* Case for adding it: none. Keeping a state separately adds one more place where the record of pending items and the state value can disagree.
* If nothing is added: no effect. What crashes and stops need is not a state per worker but a single fact: "is the whole run shutting down?" (§3.3).
* Recommendation: do not add it.
* Document changes: none.

### 3.3 Consistency between worker crashes and stops: needed

First, what is not adopted:

* Distinguishing the reports of a running test from those of a parked test. pytest-xdist makes a run fail only through the failure report of the crash item that the scheduler returns [source]. If the scheduler did not return the waiting test of a worker that died while parked, the run would end without any failure. The current rule (the first pending item) is correct.
* The reports of crash items and of items that were not run are already distinguished (concept §5.4, §5.5).
* Handling stops and worker crashes separately. With the two additions below, there is a single rule, whatever caused the shutdown.

**Gap 1. The barrier can be reached even after a stop**

* Problem in the current design: architecture §2 says only that "no verdicts are given after a crash". But for `-x` and `--maxfail` as well, pytest-xdist keeps processing reports and completion events after sending the shutdown command, until all workers have exited. 3.8.0 and the development version behave the same [source]. If the remaining tests of the current wave all finish in the meantime, the barrier is reached, and according to the document the verdict for the next wave is written.
* Basis: the outcome of a parked test released by the shutdown command depends on when it reads the verdict. If there is no verdict yet, it does not run; if one has already been written, it runs or is reported as skipped. This is the same race as in the rejected alternative for worker crashes (open item 1).
* If nothing is added: after `-x`, tests of a later wave occasionally run or are reported as skipped. The results then differ from a sequential run (concept §6.4), and the `-x` test of architecture §6 can fail intermittently. Moreover, an item sent to a worker that has received the shutdown command stays pending, and when the worker exits normally, it fails pytest-xdist's check that no items are pending [source].
* Recommendation: extend the rule from crashes to every shutdown: "Once pytest-xdist has begun sending the shutdown command, no verdicts are written and no items are sent." How to detect this is decided inside the scheduler. pytest-waves never sends the shutdown command to a parked worker, so if such a worker is shutting down, the whole run is shutting down.
* Document changes: change one sentence in architecture §2 (Scheduler) and add one clause to architecture §3 (Stopping and crashes). Add to architecture §6 one line for a test in which the barrier is reached after a stop.

**Gap 2. A worker crash without a crash item**

* Problem in the current design: architecture §2 says that on a worker crash the first pending item of that worker is returned. It does not cover the death of a worker with no pending items, that is, a worker whose last test's completion event has arrived and that has not exited yet. pytest-waves ends a worker early when it has no group to take, so such workers appear while later waves remain.
* Basis
  * In this case pytest-xdist issues no failure report, and since the restart limit is 0, it sends the shutdown command to all workers [source]. If no test has failed, the exit code is 0 [source].
  * In the development version, an exception in a worker's session-finish hook also takes this path. With 3.8.0, a worker still sends the event saying that it has finished even when such an exception occurs, but the development version changed how the hook is wrapped, so the worker no longer sends that event [source, run].
  * With the default restart limit, pytest-xdist would replace the worker and continue the run. Fixing the limit at 0 is what turns this case into a truncated run.
* If nothing is added: the run ends with exit code 0 even though later waves did not run. The summary shows only one line saying that a worker died. In CI, the run looks like a pass.
* Recommendation: if a worker goes down with an error, make the run fail. If the run has already failed or been stopped, leave it as it is. This can be detected through the public pytest-xdist hook that is called with the error when a worker goes down [source], and the exit code can be changed in the session-finish hook [run]. The alternative is to document this in the README as a known cost; it is not recommended, because it is a truncated run that looks like a pass.
* Document changes: one line each in architecture §2 (Scheduler) and in the table of architecture §4, and one test line in architecture §6. One clause of the README's sentence on worker crashes changes as well.

### 3.4 Managing pytest-xdist compatibility: verify during implementation

* Risks in the current design: the integration points change between versions. Between 3.8.0 and the development version, the arguments of a scheduler call (open item 9), the forwarding of worker usage errors and the way the session-finish hook is wrapped (§3.3, gap 2) all changed [source].
* Case for adding it
  * A version range is needed. It is decided during packaging, and plan §8 already covers it. Writing it in the architecture document as well would put it in two places.
  * The verification policy is in open item 9 (run the functional tests whenever a version is raised). The one addition is that CI runs the functional tests with the lowest supported version, the latest version and the development version. That belongs to the CI entry of plan §8.
  * There is no basis for an adapter layer. The scheduler receives six calls and has four attributes, and two calls are made on the worker object; that is all. Another layer of wrapping would still need fixing in the same places when pytest-xdist changes.
  * The dependencies do not all gather in scheduler.py. The hooks have to be in plugin.py, and the worker's reading of verdicts relies on how the worker waits for items. The table in architecture §4 is the list of these dependencies; keeping that table accurate is enough.
* If nothing is added: no effect.
* Recommendations
  * Do not add an adapter layer. Keep the boundary between plugin.py and scheduler.py as it is.
  * Add to the table in architecture §4 during implementation: the shutdown flag of the worker object (§3.3), and how to know the number of workers (needed to tell whether collection has completed; a public hook provides it [source]).
  * Revisit when the lowest supported version is raised to the next pytest-xdist release: once pytest-xdist forwards worker usage errors as they are, the path that sends configuration errors through the channel (architecture §2) can be removed.
* Document changes: none for now. The three versions for CI go into plan §8 during the release preparation.

## 4. Other omissions: needed

**The meaning of the scheduler attribute tests_finished**

* Problem in the current design: architecture §4 says only that pytest-xdist reads this attribute. pytest-xdist checks the value after handling each event and, if it is true, sends the shutdown command to all workers [source]. The built-in schedulers set it to true when there is nothing left to hand out and every worker has fewer than two pending items [source], so that the last item is released by the shutdown command.
* Basis: a parked worker has one pending item. Under the built-in schedulers' definition, the value would become true as soon as the workers are waiting or running their last tests, and pytest-xdist would send the shutdown command, releasing the parked tests without a verdict. "Nothing is sent to a parked worker" is a rule of the scheduler, so it cannot prevent this.
* If nothing is added: an implementation modeled on the built-in schedulers would end with exit code 0 without running the tests of later waves and without reporting them.
* Recommendation: state that "tests_finished is true only after the completion events of all tests have arrived". In the parking test of architecture §6, specify a scenario in which one worker waits while another runs the last test.
* Document changes: one sentence in architecture §4 and one clause in architecture §6.

No other omission that needs a new component or contract was found.

## 5. What survived attempts to break it

* Waiting time does not count toward the duration or the timeout of a test. A worker waits for its next item before it calls the runtest protocol [source].
* At the barrier, no report is missing from the wave outcome. A worker sends a test's reports before the test's completion event, and the controller handles events in the order it receives them [source].
* A worker sends its test list after writing its classification. pytest-xdist's end-of-collection hook has no ordering specified, so it is called after tryfirst implementations [source].
* The worker restart limit is changed at the right time. The distributed session is created in pytest-xdist's configuration hook (trylast), which reads the limit at that point [source].
* A worker that fails under `-x` stops by itself and leaves the items it has received unrun. pytest-xdist does not check that worker's pending items, so this causes no problem [source].
* The channel's rationale that the controller rejects unknown events (open item 2) still holds [source].

## 6. Final assessment

1. The current architecture can stay as it is: five components, five modules, the file-based channel and the parking approach.
2. Three things have to be added before implementation: the rule after the shutdown has begun (§3.3, gap 1), worker crashes without a crash item (§3.3, gap 2) and the meaning of tests_finished (§4).
3. To verify during implementation: the channel's file names and cleanup (§3.1), the integration points to add to the table in architecture §4 and the version range and CI (§3.4), and every [source] judgment in this review.
4. Unnecessary additions: a channel protocol abstraction and identification rules (§3.1), distinguishing worker states (§3.2), distinguishing the reports of running and parked tests (§3.3) and an adapter layer (§3.4).
5. No new component or module is needed.

**Decisions to make**

1. Whether to report an error when there is a next item but no verdict (§3.1). The recommendation is to adopt it.
2. Whether to put the two rules of §3.3 and the one sentence of §4 into the architecture document. The recommendation is to adopt them. Gap 2 also changes a sentence of the README.

## 7. How to recheck

**Source** (line numbers refer to pytest-xdist commit 5467a24)

* `src/xdist/dsession.py`: the run phase, which keeps going after the shutdown command (136–151), where tests_finished is checked (172), the check at a normal shutdown (229–231), worker crashes (252–281)
* `src/xdist/remote.py`: the session-finish hook (142–156), where a worker waits for its next item and the next item when it is released by the shutdown command (218–229), the end-of-collection hook (265–278)
* `src/xdist/scheduler/loadscope.py`: tests_finished (124–135), where nothing is sent to a worker that is shutting down (340)
* `src/xdist/newhooks.py`: the public hook that receives the list of workers (33), the public hook called when a worker goes down (84)
* For 3.8.0, run `git fetch --depth 1 origin tag v3.8.0`, then `git show v3.8.0:<file>`.
* pytest 9.1.1, `_main` in `_pytest/main.py`: determines the exit code from the number of failures and the number of collected tests.

**Running** (pytest 9.1.1, pluggy 1.6.0)

* Skipping the runtest protocol leaves no report and exit code 0. In a directory with the conftest.py below and one failing test, `SKIP_RUN=1 python -m pytest -q` prints "no tests ran" and exits with code 0. Adding `FORCE_FAIL=1` makes the exit code 1.

```python
import os
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    return True if os.environ.get("SKIP_RUN") == "1" else None


def pytest_sessionfinish(session, exitstatus):
    if os.environ.get("FORCE_FAIL") == "1" and session.exitstatus == 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
```

* The difference between the two ways of wrapping a hook. When the inner implementation raises an exception, `hookwrapper=True` runs the code after `yield`, and `wrapper=True` does not. Running the following with `python` prints `Old True` and `New False`.

```python
import pluggy

spec, impl = pluggy.HookspecMarker("x"), pluggy.HookimplMarker("x")


class Spec:
    @spec
    def finish(self): ...


class Inner:
    @impl
    def finish(self):
        raise RuntimeError


class Old:
    @impl(hookwrapper=True)
    def finish(self):
        yield
        ran.append(1)


class New:
    @impl(wrapper=True)
    def finish(self):
        result = yield
        ran.append(1)
        return result


for wrapper in (Old, New):
    ran = []
    pm = pluggy.PluginManager("x")
    pm.add_hookspecs(Spec)
    pm.register(Inner())
    pm.register(wrapper())
    try:
        pm.hook.finish()
    except RuntimeError:
        print(wrapper.__name__, bool(ran))
```

## 8. Adoption (2026-12-01)

Both decisions of §6 were made as recommended and put into the documents.

* Architecture document: §1, §2 (Wave state, Scheduler), §3 (Parallel run; Stopping and crashes), §4 (the table and the scheduler attributes), §6, §7 and §8.
* The README's sentence on worker crashes; open items 1, 2, 4, 9 and 10; plan §1, §5, §6 and §8.
* Deviation from the recommendations: for gap 2 of §3.3, the exit code is not changed; a failed collection report is issued for that worker instead. Changing only the exit code would leave no trace in the reports and would contradict the principle that pytest determines the exit code (concept §9, principle 7). A failed collection report is what pytest-xdist's built-in schedulers use to report that the workers collected different tests [source]. That a failed collection report issued in the run phase is reported as one error and makes the run fail is checked by check 8 of `python verify_order_hook.py` [run].
* The first check by running in §7 (skipping the runtest protocol leaves no report) was put into the same check 8.
* Reconsidered: §3.3 did not distinguish the reports of a crash during parking, on the grounds that "if the waiting test is not returned, the run ends without a failure". Once gap 2 was adopted, those grounds no longer held. So it was changed the same day: the waiting test is not reported as failed, and an error is reported for the worker instead (architecture §2, §3; open item 10).
* The same day, the line limit of the architecture document (150 lines) was removed (plan §7). Two tests in architecture §6 that had been merged into one line to stay within the limit were split again.

## 9. What was verified during implementation

This section records, for each stage, what was verified during implementation from the list in §6, item 3. The verification status of each statement is in the architecture document.

**Stage 2** (2026-12-01; pytest-xdist 3.8.0 and the development version 5467a24, pytest 9.2.0 and 9.1.1)

* Cleanup of the channel (§3.1): the directory is removed after all workers have exited. The removal happens when pytest cleans up the configuration (open item 2). The functional tests check that the channel exists when the workers exit and that it is gone after the run.
* File names in the channel (§3.1): each classification file is named after the number the controller gives a worker. A worker id is also a string the user can choose, so the reason §3.1 gave for wave names applies to it as well (open item 2). The names of the verdict files are left for stage 4.
* Integration points added to the table in architecture §4 (§3.4): one, the function registered for config cleanup. The shutdown flag of the worker object and how to know the number of workers are left for stage 3.
* [source] judgments now verified by running
  * A worker sends the collection-finished event after writing its classification (§3.1, §5). When the controller receives that event, that worker's classification is in the channel. Whether the test list the controller then receives is the reordered one is checked by the order tests of stage 3.
  * The development version forwards worker usage errors to the controller, and 3.8.0 does not (§3.4). This was run with a copy changed so that the workers raise the configuration error themselves (open item 11).
  * Recorded in the architecture document and in plan §2: when the distributed session is created, the worker input, where the collection-finished hook is called and a UsageError raised in the controller.
* One judgment had missed a condition, and a missed condition counts as wrong (decided on 2026-12-02): the collection-finished hook is not called once pytest-xdist has begun to stop the run. The resulting difference from the sequential run is kept as a known difference (open items 9 and 11).
* Fixed after the code and the documents were reviewed separately once the implementation was done (the same day): the use of worker ids in file names (open item 2), and five rules that had no tests (the plan without pytest-xdist, workers not raising errors, the time the channel is created and two rules on when it is removed).

**Stage 3** (2026-12-02; pytest-xdist 3.8.0, pytest 9.2.0, Python 3.14.10)

* Integration points added to the table in architecture §4 (§3.4): the shutdown flag of the worker object, which the scheduler checks before it sends a worker anything, and the number of workers. The number is that of the workers the controller has configured through `pytest_configure_node` by the time pytest-xdist creates the scheduler; that hook already numbered the workers for the channel. The hook that receives the list of workers (§7) is not needed.
* [source] judgments now verified by running
  * The meaning of tests_finished (§4). A scheduler that defines it as the built-in schedulers do releases a parked test before its wave starts: the mutation check runs the tests against such a scheduler, and the parking test fails.
  * Waiting time does not count toward the duration of a test (§5). The parked test is sent its next item only when its wave starts, and its duration leaves out the wait. A test of the timeout is not possible without pytest-timeout; the wait happens before the runtest protocol, as the duration shows.
  * The scheduler interface and the sending of items (§3.4): the calls and attributes listed in architecture §4. Two calls are exercised only in part: remove_node only for workers that exit normally, and remove_pending_tests_from_node not at all, because pytest-xdist makes that call only after the steal command, which the scheduler does not send.
* One judgment had missed a condition, and a missed condition counts as wrong: that pytest-xdist creates the scheduler before the workers collect (architecture §3, Parallel run, step 1; plan §2). pytest-xdist starts the workers one after another and creates the scheduler only then, and with `-n 8`, four workers had finished collecting before it was created. What the statement is used for holds: pytest-xdist handles a worker's test list only after it has created the scheduler. On 2026-12-02 the statement was changed to say so and marked verified by running.
* Left for stage 5
  * The check at a normal shutdown that no items are pending (§7). The scheduler of stage 3 does not yet return crash items (architecture §7).
  * The shutdown flag of the worker object (§3.3). The scheduler sends a worker the shutdown command only when no group is left for it, so in stage 3 nothing is left to send afterwards, and the flag changes only whether the shutdown command is sent again. It matters once pytest-xdist sends the shutdown command while items are left, after a stop or a crash; the mutation check showed that no stage 3 test depends on it.

**Stage 4** (2026-12-02; pytest-xdist 3.8.0, pytest 9.2.0, Python 3.14.10)

* File names in the channel (§3.1): the verdict files are named after the position of the wave in the declaration. A functional test runs waves whose names contain a path separator (open item 2).
* Missing verdict (§3.1, decision 1 of §6): a test that has a next item but no verdict is reported as an error, and a test that the shutdown command released without a verdict is not reported. A correct run never misses a verdict, so the functional test makes the controller leave out the verdict for one wave. Where the error is reported was decided during the implementation (open item 4).
* [source] judgments now verified by running
  * At the barrier, no report is missing from the wave outcome (§5). In the parking test, the last test of the wave fails, and the wave of the parked test is blocked.
  * In normal operation, the only tests without a verdict are those released by the shutdown command, and the worker then receives no next item (§3.1). In the test of a missing verdict, the tests released by an item had a next item, and the one released by the shutdown command had none.
  * Gap 1 of §3.3 exists. In scratch runs with `-x` in which the remaining test of the current wave finished after the stop, the barrier was reached and the verdict for the next wave was written, and the waiting test was reported as skipped in 3 of 12 runs. The rule that closes the gap comes with stage 5.
* One judgment had missed a condition, and a missed condition counts as wrong: architecture §3 (Stopping and crashes) said that after a stop each worker runs the items it has already received, while §5 of this review had said that a worker that fails under `-x` stops by itself. Scratch runs with `-x` showed that §5 was right. The review of stage 4 found two more conditions in the source: a worker also stops on its own when a plugin stops its session, and an interrupt does not go through the shutdown command. A scratch run checked the interrupt of the controller. The statement was corrected on 2026-12-02 and stays "verified from source" until the `-x` tests of stage 5 confirm it (architecture §7; open items 1 and 9).
* Left for stage 5
  * The rule after the shutdown has begun and worker crashes without a crash item (§3.3, gaps 1 and 2), and the two items left for stage 5 by stage 3.
  * In a parallel `-x` run, a test that another worker has already received still runs (`test_more`, 5 of 5 scratch runs), so the `-x` test that runs both ways needs expected outcomes for each mode. The first handout makes this deterministic: that worker receives `test_more` and its next item before any test runs. This matches concept §5.4.
  * When the `-x` test runs both ways, the both-ways mark goes back on the module of `tests/test_failure.py`, as `tests/conftest.py` describes.

**Stage 5** (2026-12-03; pytest-xdist 3.8.0, pytest 9.2.0, Python 3.14.10)

* The rule after the shutdown has begun (§3.3, gap 1): in a functional test, the remaining test of the current wave ends after `-x` has stopped the run, so the barrier is reached, and no verdict is written; the waiting test is neither run nor reported. §3.3 left it to the scheduler to tell that the shutdown has begun. In the stage 5 implementation, the sign was that every worker is shutting down; since the review of stage 5, a parked worker that is shutting down is a sign as well, as §3.3 suggested. Either sign stops the verdicts; items stop for each worker on its own, when it is shutting down (open item 1).
* Worker crashes without a crash item (§3.3, gap 2): the error for the worker is a failed collection report issued in the hook that pytest-xdist calls when a worker goes down (§8). Functional tests cover a worker with no item left, a parked worker and a worker handling a blocked wave.
* [source] judgments now verified by running
  * pytest-xdist issues no failure report for a worker that goes down without a crash item, and with the restart limit of 0 it shuts the run down (§3.3, gap 2): without the error report, the mutation check shows such a run passing.
  * The worker restart limit is changed at the right time (§5): no worker is started in place of one that crashed.
  * A worker that fails under `-x` stops by itself and leaves the items it has received unrun, and pytest-xdist does not check that worker's pending items (§5).
  * After sending the shutdown command, pytest-xdist keeps passing reports and completion events to the scheduler (§3.3, gap 1).
* The items left for stage 5 by stage 3
  * The check at a normal shutdown that no items are pending: the scheduler now returns crash items, and a worker that exits normally has none. An item sent after the shutdown command stays pending, and the worker's normal exit then ends the run with an internal error: the mutation check shows it in the test of a worker crash.
  * The shutdown flag of the worker object: its entry is back in the mutation check.
* The item left for stage 5 by stage 4: the `-x` test runs both ways, with expected outcomes for each mode, and the both-ways mark is back on the module of `tests/test_failure.py`.
* Not exercised: the interrupts of architecture §3 (Stopping and crashes) stay "verified from source". This was decided after the review of stage 5; the reasons are in the opening paragraph of the architecture document. The failed write to a worker whose process has exited, before the controller's end of its pipe is closed, stays "verified from source" as well (architecture §4): only holding the thread that receives the worker's events would reach that moment. For it, the source of execnet 2.1.2 and of its development version (commits 8834244 and 0bdcb28) was read.
* The review of stage 5 (2026-12-03) found a missed condition by reading the source, not by running: the thread that receives a worker's events sets the worker's shutdown flag as soon as its channel closes, before the controller handles that. With every worker shutting down as the only sign, a parked worker that went down could let the completion of another worker's test reach the barrier first: the next wave started, and the parked test, which never ran, was reported as failed. The rule was changed, and a functional test reproduces that order without depending on timing (architecture §7; open items 1 and 9).
* Further rounds of the review of stage 5 (2026-12-03) found that a worker going down between two tests had its next test, which never ran, reported as failed, and that a send to a worker that had gone down, before its flag was set, ended the run with an internal error. Both were reproduced as tests and fixed: a crash item must be a test that has started (open item 10), and a failed send is taken as the worker having gone down (open item 1). They also recorded a limit of the rule after the shutdown, without a test: a worker with no test left, or a parked worker until its flag is set, can go down while another worker reaches the barrier, and the next wave then starts (open item 1).
* Behavior that the fixes rely on, verified by running: pytest calls `pytest_runtest_logstart` before setup, and a worker sends it before any event of its going down; a send to a worker that has gone down can raise OSError (architecture §4), which the worker object's shutdown() catches and send_runtest_some does not. The last is verified by running once the controller's end of the worker's pipe is closed, and from source before that (open item 9).
* Since a crash item must have started, a test sent after the shutdown command no longer trips the check at a normal shutdown that no items are pending: it never starts, so the scheduler names no crash item. The crash test now checks the commands that the workers are sent instead, so that the entry for the shutdown flag of the worker object stays killed.

**Release preparation, part 1** (2026-12-03)

* The version range and CI (§3.4) were decided (open item 13): Python 3.11 or newer, pytest 9.0 or newer and pytest-xdist 3.8.0 or newer, without upper bounds. CI runs the functional tests with the lowest supported version, the latest version and the development version of pytest-xdist, as §3.4 recommended; since the decisions on the report of part 1, the latest version runs on every declared Python version as well. The three versions are in plan §6, to which plan §8 refers. Every job passed on 2026-12-03; the versions each job ran with are in architecture §7.
* The lowest supported version of pytest-xdist is 3.8.0, so the path that sends configuration errors through the channel stays (§3.4; open item 11).

**Stage 6** (2026-12-05, reviewed on 2026-12-06; pytest-xdist 3.8.0 and the development version da9a305, pytest 9.2.0, Python 3.15.2)

* The stop of a group at its first failure was decided after this review, for 0.2.0 (open item 17), so it is not in the list of §6, item 3. No integration point was added to the table in architecture §4. Its rows for `pytest_runtest_setup` and `pytest_runtest_logreport` now include the stop of a group and the scheduler's note of its first failed test.
* Statements of architecture §2 verified from source for stage 6, now verified by running
  * pytest calls `pytest_runtest_logreport` in the process that runs a test, with the reports of its setup, call and teardown before the next test starts, in a worker as in a sequential run (pytest 9.2.0, `_pytest/runner.py`; pytest-xdist, `xdist/remote.py`). The tests of `tests/test_stop.py` stop groups after failures in each phase, in both modes.
  * The controller handles the reports of a test before any later event of the same worker, such as the start of its next test or its going down. The thread that receives a worker's events puts them into the controller's queue in the order they arrive, its going down included, and the controller's loop takes them from that queue in turn (pytest-xdist 3.8.0 and da9a305, `process_from_remote` in `xdist/workermanage.py` and `loop_once` in `xdist/dsession.py`). The crash tests of stage 6 rely on it: a worker goes down in the teardown of a test that the stop skips, in that of the test that stopped its group, and after the reports of a test that the stop skips, whose teardown fails, before its completion event. The first wording of this statement, that the reports reach the controller before the next test of the same worker starts, was not literally true, since a worker does not wait for the controller (open item 9).
* The review of stage 6 (2026-12-06) found four rules of the documents that no test checked: a test of a blocked wave keeps the block as its reason when its group has stopped as well; a failure in a group that stops fails its wave; the first failure of a group is the one that the reasons name and that the scheduler notes; and only the tests of one group, a wave and a key, must agree on `stop_on_failure`, so the same name in two waves need not. It also found six changes that the mutation list lacked and that passed all 211 tests. Its reproductions gave the same outcome every time, sequentially and with `-n 2` (the crash with `-n 1` and `-n 2`). Tests were added for the four rules and entries for the six changes, and each change is killed by the new tests (architecture §7).
* A full mutation check takes longer than a command may run in the environment of the stage, so a run of it can now be split into parts with `--part K/N` (plan §6).
