# Plan for writing the pytest-waves architecture document

Revision history:

* 2026-11-30: revised to reflect that there was no README yet and that the project would be released as open source. The same day, it was decided not to publish the design documents and to split the repository in two (§1).
* 2026-12-01:
  * The public interface, the README draft and the architecture document were settled, and the open items list was cleaned up (§5). The work of this plan is done; what remains is the implementation and the release preparation (§8).
  * It was decided that pytest-waves leaves alone the runs that use no configuration (concept §4, opening paragraph, and concept §8.1).
  * It was decided to merge the repositories into one and to publish the design documents as well (§1; this reversed the split decided on 2026-11-30).
  * The candidate additions to the architecture were reviewed (§5, step 8). The decisions were put into the architecture document, the README and the open items list, and the layout of the repository was settled (§1).
  * The line limit of the architecture document was removed (§7).
  * It was decided that when a parked worker dies, an error is reported for the worker instead of for the waiting test (open item 10).
  * The names of the package and the plugin and the locations of the code and the tests were decided, and the skeleton was created (open item 12).
  * The four questions from the stage 1 implementation were decided (open items 5, 6 and 11).
  * The mutation check of the tests was added to the repository as a script (§1, §6).
  * The tests of architecture §6 were assigned to the implementation stages (architecture §7), and stage 2 was implemented. How to set up the test environment was documented (§6).
* 2026-12-02:
  * The questions left after the stage 2 implementation were decided: a blocked wave has not started (architecture §2, §3 and §6; concept §9, principle 5), parking takes the nearest later wave that still has an unassigned group (architecture §2 and §6), and the difference in a run stopped with collection errors is kept (open item 11). `CLAUDE.md` now says how to handle a wrong assumption, behavior without a basis and the results of the mutation check, and that the search for the places to change covers the whole repository.
  * The target test environment was decided: Python 3.14 at its latest patch release with the latest pytest and pytest-xdist. Runs against other versions are no longer required (§6).
  * Stage 3 was implemented (architecture §7). A run in `tests/` that has not ended within 20 seconds is now interrupted, so that a change that makes a parallel run hang shows in the mutation check as failed tests (§6).
  * The questions left after the stage 3 implementation were decided. How the workers receive their first items and that worker crashes are left to stage 5 were confirmed (architecture §2 and §7; open item 1), and so was the time limit; the mutation check is run on Linux or macOS, because on Windows nothing interrupts a run that hangs (§6). The stage 3 record now says what a worker crash does before stage 5 (architecture §4 and §7). A "verified from source" statement had missed a condition: it said that pytest-xdist creates the scheduler before the workers collect (or have finished collecting, §2). With `-n 8`, four workers had finished collecting before the scheduler was created. What the statement is used for holds, since pytest-xdist handles a worker's test list only after it has created the scheduler, and the statement now says so (architecture §3 and §7; open item 9). `CLAUDE.md` now says that work which does not rely on a wrong assumption may be finished and committed while the wrong statements stay unchanged until the user decides, and that the mutation check runs on Linux or macOS. The suffix that `--dist loadgroup` adds to node ids comes from pytest-xdist, so concept §6.2, open item 5 and the README stay as they are (open item 9).
  * Stage 4 was implemented (architecture §7). The verdict files are named after the position of the wave in the declaration (open item 2), and a worker reports a test that has a next item but no verdict as an error at the very start of its setup (open item 4). A test of the names of the verdict files was added to architecture §6.
  * The questions left after the stage 4 implementation were decided. Where a worker reports a test that has a next item but no verdict, the names of the verdict files, that the `-x` test stays sequential until stage 5, the test of the tryfirst of the workers' runtest hook without a line in architecture §6, and that the tests produce a missing verdict by changing the controller were confirmed (architecture §3, §6 and §7; open items 2 and 4). A "verified from source" statement had missed conditions: architecture §3 (Stopping and crashes) said that after a stop each worker runs the items it has already received, and that an interrupt goes through the shutdown command as well. It now names the worker that stops on its own, the interrupt of the controller and the worker that is interrupted itself, and a scratch run checked the interrupt of the controller before it was written. It stays "verified from source", because a scratch run is not verification by running; the `-x` tests of stage 5 confirm it (architecture §7; open items 1 and 9). What the `-x` test needs in stage 5 is recorded in review §9.
* 2026-12-03:
  * Stage 5 was implemented (architecture §7). When `waves` is declared, the worker restart limit is 0. The scheduler returns the crash item of a worker that crashed and, once pytest-xdist has shut the workers down, writes no verdict and sends no item. A worker that goes down with an error and has no crash item gets an error report. How the scheduler tells that pytest-xdist has shut the workers down is in open item 1. The `-x` test runs both ways, with expected outcomes for each mode. A full mutation check now takes about 190 minutes (§6).
  * The questions left after the stage 5 implementation were decided. The error reported for a worker without a crash item, setting the restart limit only when `waves` is declared, the wait before a verdict is read in two tests and the expected outcomes of the `-x` test for each mode were confirmed. The test of crashed workers in a run that is left alone got a line in architecture §6 and a place in the table of architecture §7. `--max-worker-restart` was added to what is not detected (architecture §1; open item 5). The interrupts stay "verified from source" (the opening paragraph of the architecture document; the second paragraph of the open items list). So does the failed write to a worker whose process has exited, before the controller's end of its pipe is closed, as decided in a later round the same day (architecture §4 and §7; open item 9). A "verified from source" statement had missed a condition: the shutdown flag of the worker object is also set by the thread that receives the worker's events, before the controller handles them. So the scheduler now also takes a parked worker that is shutting down as a sign that the run is being shut down, and a test reproduces the order (architecture §2, §4 and §7; open items 1 and 9). `CLAUDE.md` now says how to review a stage.
  * The second round of the review of stage 5 kept the sending of items as it is: either sign that the run is being shut down stops the verdicts, and items stop for each worker on its own; stopping them by the same signs was rejected (architecture §2; open item 1). The statements that all workers are shutting down only once pytest-xdist has shut them down now add that they may have gone down by themselves.
  * The later rounds of the review of stage 5 were decided. A worker that went down between two tests had its next test, which never ran, reported as failed: a crash item must now be a test that has started (architecture §2 and §4; open item 10). The condition that the wave of a crash item has started is then redundant, since a test starts only once its wave has started; it stays, without a mutation entry (architecture §7). A send to a worker that had gone down, before its flag was set, ended the run with an internal error: a failed send is now taken as the worker having gone down (architecture §2 and §4; open item 1). The test of a failed send does not assert whether the next wave starts. The limit of the rule after the shutdown is recorded without a test, and the README's "No later wave starts" does not cover it (architecture §2; open item 1). The opening paragraph of the architecture document says what the marks of statements about such moments mean: "its parts are verified by running; no test reaches that moment" and "reached by a test but not asserted". `CLAUDE.md` now says that a review keeps a reproduction as a test once the finding is fixed; records an accepted limit without a test, and does not assert it in a test that reaches its moment; and brings about by fault injection an order that only a held thread of pytest-xdist or execnet would reach, recording what else differs from the real order and why that does not change what pytest-waves does.
  * A further round of the review of stage 5 corrected three statements and recorded two decisions. The line of architecture §6 on surplus workers names what that test exercises, since pytest-xdist's check at a normal exit no longer comes into play; that no behavior was changed for that is decided in open item 10, with keeping the check for workers that went down with an error as the rejected alternative (architecture §6 and §7). A send to a worker that has gone down can raise OSError, but a process forked in the worker without running a new program keeps the worker's end of the pipe open, and the write does not fail while it runs (architecture §2, §4 and §6; open items 1 and 9). Architecture §7 keeps the qualification that the failed write raises BrokenPipeError on Linux and macOS. `CLAUDE.md` now says that a list of places in a request does not replace the search for every place that states the same thing.

## 1. Deliverables and principles

* There are two deliverables.
  * A `README.md` draft (at most 80 lines): what pytest-waves does, how to use it (the public interface), what it does not do and the supported versions. The user interface is documented here and nowhere else.
  * `pytest-waves-architecture.md`: which components and hooks enforce the rules of the concept document and the settled decisions. It covers only the internals and refers to the README for the interface.
* There is one repository (decided on 2026-12-01, reversing the 2026-11-30 decision to "split the repository in two and not publish the design documents").
  * The concept document, the architecture document, the open items list, this plan, `check_docs.py`, `verify_order_hook.py` and `verify_interface.py` live in the same public repository as the code, the tests and `README.md`.
  * Reason for the reversal: the only gain from splitting was keeping the working documents out of view, while it would have added procedures and rules for working across two repositories (how to open the other repository alongside, the direction of references, not quoting private documents). Open-source projects that have design documents usually keep them with the code.
  * The records of reversed decisions and the rejected alternatives are published as they are.
  * Layout (2026-12-01): `README.md` and `CLAUDE.md` are at the repository root, and the design documents and the verification scripts are in `docs/design/`. The code is in `src/pytest_waves/` and the tests are in `tests/` (open item 12). The script that checks the tests (`mutation_check.py`) is in `tests/` as well, because its list follows the lines of the code and is changed together with the code and the tests. `CLAUDE.md` records where the documents are and the procedure for changing them.
* Nothing goes in without a basis in the concept document or in a settled decision. The only errors handled are those in the concept document (the two configuration errors, mismatched test lists between workers, worker crashes), those decided in open item 11 (the form of the markers, wave names used in settings, wave names declared twice) and the one decided in open item 4 (tests that are missing a verdict).
* A public interface is hard to change after release. It is therefore kept as small as possible and follows the conventions of pytest plugins (registered markers, options whose names include the plugin name, pytest's configuration system).
* Only what the README documents is the public interface. Everything else (the scheduler, the format of the channel files, the module structure) is internal and may change along with pytest-xdist. This boundary is stated at the top of the architecture document.
* The README states what pytest-waves does not do. After release, this is the basis for keeping the scope small. The content comes from concept §7 and from the records of what was excluded from the first release.
* Out of scope: what was excluded from the first release (open items 3, 4, 8 and 10), `needs` (open item 7), the implementation and the release preparation (§8).

## 2. Inputs

* `pytest-waves-concept.md`: the rules to follow
* `pytest-waves-architecture-open-items.md`: the settled decisions (open items 1, 2, 5, 6, 9 and 11) and the records of exclusions
* `verify_order_hook.py`: evidence from actual runs for the sequential run (where the ordering is applied, runs that use no configuration, configuration errors)
* `README.md`: the public interface settled on 2026-12-01
* `verify_interface.py`: evidence from actual runs for the public interface; it also runs the examples in the README

Everything confirmed by running sequential runs is in `verify_order_hook.py` (2026-12-01): where the ordering is applied, configuration errors, runs that use no configuration, failure handling and the plan (`--waves-plan`). The same day, two pytest behaviors that parallel runs rely on were added (the reporting of tests that are not run, and a collection report issued in the run phase).

Three findings from checking the interface go into the architecture document (2026-12-01):

* `--waves-plan` given with `-n` must turn distribution off. pytest-xdist creates the distributed session at the very end of the configuration phase, and only when a distribution mode is enabled and there is a list of workers (confirmed in the source, and by running in the stage 2 tests on 2026-12-01).
* If the plan is printed by intercepting the run phase, it is printed even when there are collection errors, and the exit code becomes 1. pytest's `--collect-only` stops in the same case and ends with exit code 2, so the same check has to be made explicitly (confirmed with a sequential run). The place that prints the plan is kept independent of the decision whether pytest-waves is on or off, because no tests may run even when pytest-waves is turned off or leaves the run alone (concept §8.1).
* The decision for runs that use no configuration (concept §4, opening paragraph). Without a `waves` declaration, the scheduler is not installed. pytest-xdist creates the scheduler before it handles any worker's test list, so this decision is based on the configuration alone (confirmed by running in the stage 3 tests on 2026-12-02). Even then, a marker on a selected test must be an error, so the workers report whether there is such a test, and the controller decides in the hook for a worker's finished collection (`pytest_xdist_node_collection_finished`) (revised the same day: the workers decide, and the controller reports their error; open item 11). This hook is called before the collected tests reach the scheduler (confirmed in the source, and by running in the stage 2 tests on 2026-12-01; those tests also revealed that the hook is not called once pytest-xdist has begun to stop the run). Sequential runs are checked with `python verify_order_hook.py`.

## 3. Decisions to make first

All four were settled on 2026-11-30. Items 1, 3 and 4 follow the recommendations.

1. Where to document the interface. The recommendation was the README: settle the interface first as a table, then write the settled interface in the README. The alternative was to keep it in the architecture document and move it to the README at release.
2. References from the README to the design documents. The README is written so that it does not point to the design documents. On 2026-12-01 the decision not to publish the design documents was reversed (§1), but this decision stayed, because users must be able to use pytest-waves with the README alone.
3. How to handle the open items list. The recommendation was to move the settled decisions (open items 1, 2, 5, 6, 9 and 11) into the architecture document and to keep the rest (the exclusion records 3, 4, 8 and 10 and the roadmap item 7) as a record of decisions. Settled decisions would then not be written in two places, and the reasons for the exclusions would stay on record. The alternative was to keep the open items list as it was and have the architecture document cite it by number.
4. When to confirm the basis of the parallel run by running it. The recommendation was to leave it to the functional tests of the first implementation stage, as open item 9 says (this wording predates the split of the implementation into stages), and to mark the architecture document "not yet verified by running". CI keeps running those checks. The alternative was to build and run verification tests before writing the documents.

## 4. Document structure

README.md

| Part | Content | Basis |
| --- | --- | --- |
| Introduction | One paragraph on what pytest-waves does with waves, groups and barriers | Concept §1 |
| Usage | Declaring waves, assigning waves and groups, the two options (printing the plan, turning pytest-waves off), a short example | Concept §4, §8; open item 11 |
| Behavior | Failure handling, sequential and parallel runs | Concept §5, §6 |
| What it does not do | What is outside its responsibility, what was excluded from the first release | Concept §7; open items 3, 4, 5 and 10 |
| Supported versions | Python, pytest, pytest-xdist (optional dependency) | To be decided in §8 |

pytest-waves-architecture.md

| Section | Content | Basis |
| --- | --- | --- |
| 1. Boundaries | The public interface is in the README; this document covers the internals. pytest-xdist is an optional dependency | The principles in §1 of this plan |
| 2. Components | Classification, wave state, ordering and skipping, scheduler, channel. One or two lines on what each component does | Concept §5, §6; open items 1, 2 and 5 |
| 3. Execution flow | Sequential runs, parallel runs, and stopping and worker crashes, each in a few steps | Concept §3, §5, §6 |
| 4. Integration points with pytest and pytest-xdist | The hooks and the scheduler interface used. For each row, whether it is public and its verification status (verified by running, verified from source) | Open items 1, 2 and 9 |
| 5. Source layout | The modules and the components each one covers | Architecture §2 |
| 6. Functional tests | The tests to write with pytest's pytester: tests for each rule of the concept, and tests that exercise the assumptions of open item 9 | The whole concept; open item 9 |
| 7. Implementation order | Sequential run, parallel collection and classification, scheduler, verdicts and workers, worker crashes | Architecture §5, §6 |
| 8. Concept cross-check | The responsible component for each rule of the concept | The whole concept |

Of the components, classification, wave state, and ordering and skipping are shared by sequential and parallel runs. Only the scheduler and the channel are specific to parallel runs, and they are not used without pytest-xdist.

## 5. Work steps

1. Decide items 1, 3 and 4 of §3 (approval).
2. Present a minimal public interface as a table and settle it (approval). Check that no name collides with an option, marker or setting of pytest or pytest-xdist. Since reading the settings through pytest's configuration system allows ini-style files as well, also decide here whether to drop the "unsupported locations" entry of open item 5. Settled on 2026-12-01. The minimal proposal (`pytest-waves-interface.md`) was moved into the README and deleted. What was decided while settling it is recorded in open items 5 and 11.
3. Write the README draft. `python verify_interface.py` checks the README's line count, public names and examples.
4. Write the architecture document draft. For sequential runs, write only what was confirmed by running, and provide verification scripts along with it (add checks for skipping blocked tests and for configuration errors to `verify_order_hook.py` in the same way). For parallel runs, carry over open items 1 and 2 and mark the verification status. The draft was presented on 2026-12-01.
5. Verify the documents with the methods of §6.
6. Review whether only the essentials remain. Remove any measures or details that are not in the concept or the decisions.
7. Settle the drafts (approval), and clean up the open items list as decided in §3, item 3. Done on 2026-12-01. Open items 1, 2, 5, 6, 9 and 11 kept their numbers, and only their rule statements were removed, because the architecture document cites these numbers as its basis.
8. Review the candidate additions. Done on 2026-12-01. Four candidates (the channel, worker states, crashes and stops, pytest-xdist compatibility) and other omissions were checked against the sources of pytest-xdist 3.8.0 and the development version. The results and what was adopted are in `pytest-waves-architecture-review.md`.

## 6. Verification methods

* The scripts are in `docs/design` and find the documents relative to their own location. The commands below are written to be run from that directory; from elsewhere, give the path to the script.
* Mechanical check: run `python check_docs.py`. It also checks the references and quotations in the other `pytest-waves-*.md` files in the directory of the concept document (for example, this plan and the architecture document) (revised on 2026-11-30).
* Concept cross-check: check in both directions that every rule statement of the concept document (a statement of what pytest-waves does or does not do) has a responsible component, and that every component and hook has a concept section or a decision as its basis. Remove anything without a basis. The result is kept in architecture §8.
* README cross-check: read the README to check that its usage, its behavior summary and its list of what pytest-waves does not do are consistent with the concept document, and that it uses the same names as the architecture document. `python verify_interface.py` checks the README's line count, public names and examples, and the names used in the design documents. It looks for the README at the repository root and counts a missing README as a failure (revised on 2026-12-01; previously, a missing README was skipped).
* Confirmation by running: for sequential runs, run the verification scripts. For parallel runs, follow the decision in §3, item 4.
* Test environment (2026-12-01, stage 2 implementation; the target was decided on 2026-12-02): Python 3.14 at its latest patch release with the latest pytest and pytest-xdist (on 2026-12-02: Python 3.14.10, pytest 9.2.0 and pytest-xdist 3.8.0). The supported versions for the release are decided in §8. At the repository root, install with `pip install -e . pytest-xdist` and run `python -m pytest`. pytest-xdist is an optional dependency of the plugin but is required by `tests/`, because the parallel-run tests actually start workers. Without it, `tests/conftest.py` refuses to start the tests and says why. Skipping those tests instead would make a run that never checked the parallel part look like a pass.
  * Runs against other versions (Python 3.13, pytest 9.1.1, older versions and the development version of pytest-xdist) are no longer required (2026-12-02). When a new pytest or pytest-xdist is released, move to it and run the tests (open item 9). Record the versions that were run in architecture §7.
  * Whether the plugin loads without pytest-xdist is checked in `tests/` with a run that disables pytest-xdist (`-p no:xdist`).
* Checking the tests (2026-12-01, after the stage 1 implementation): a mutation check shows whether the functional tests in `tests/` detect changes in the implementation. Run `python tests/mutation_check.py` from the repository root. It breaks one rule of the implementation at a time in a copy of `src/`, runs the tests against that copy and reports the changes for which all tests passed. The list of changes and how to read the results are at the top of the script. The check cannot report changes that are not in its list. Because the parallel-run tests start workers, a full run takes about 190 minutes (85 minutes for the 78 entries of stage 3 and 129 minutes for the 95 entries of stage 4, 2026-12-02; 186 minutes for the 109 entries of stage 5, 2026-12-03). To check only the part of the implementation you edited, select the matching changes by passing words from their names. Changes whose effect shows differently depending on the pytest-xdist version (a worker raising a configuration error itself) were also run against the development version.
  * A change to the scheduler can make a parallel run hang: a worker waits for an item that never comes, and the controller waits for the worker. So `tests/conftest.py` interrupts a run that has not ended after 20 seconds, where the platform allows it (not on Windows; 2026-12-02, stage 3 implementation). The test that started the run then fails, and the check goes on with the next test. A run of these tests takes a few seconds. On Windows nothing interrupts such a run, and `_run_tests` in `tests/mutation_check.py` has no timeout of its own, so the check would hang at the first change that makes a run hang. Run the mutation check on Linux or macOS.

## 7. Conditions for settling

* `check_docs.py` reports no problems
* The concept cross-check has no gaps, and no component or hook lacks a basis
* The README is at most 80 lines
* Approval

The line limit of the architecture document (at most 150 lines) was removed on 2026-12-01. The number had no basis. Keeping to it meant appending new sentences to long lines and merging unrelated items into one line, so the line count no longer measured the amount of content and only damaged the form. Keeping only the essentials is the job of the principle in §1 (nothing goes in without a basis) and of the concept cross-check in §6. The README limit stays: it keeps what users have to read short, and `verify_interface.py` checks it.

## 8. Release preparation (outside the scope of this plan)

Noted here so that it is not forgotten. It is done separately before release.

* License. MIT is recommended, the same license as pytest and pytest-xdist.
* Decide the supported versions and package the project. The names and the plugin registration were decided on 2026-12-01 (open item 12), and `pyproject.toml` contains only those. The version number (currently `1.0.dev0`), the author and the repository URL are filled in at this point.
* CI (Linux, Windows). Run against the lowest supported, the latest and the development version of pytest-xdist (2026-12-01 review). A changelog and a contribution guide.
* PyPI name. A search on 2026-11-30 found no project named `pytest-waves`. Check again right before registering.
