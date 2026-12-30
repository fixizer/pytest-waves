# Working on pytest-waves

These are the procedures for working in this repository. Claude Code and human contributors follow the same procedures.

## Documents

* `README.md`: the public interface. Describe the setting keys, markers, options and report attributes here and nowhere else.
* `CHANGELOG.md`: the changes of each release (see "When implementing" and "When releasing").
* `CONTRIBUTING.md`: for contributors; it points to this file and to the plan document.
* `docs/design/pytest-waves-concept.md`: the rules that pytest-waves must follow.
* `docs/design/pytest-waves-architecture.md`: the components and hooks that enforce the rules, the list of functional tests and the implementation order.
* `docs/design/pytest-waves-architecture-open-items.md`: the rationale for the decisions, the rejected alternatives and what was left out of the first release.
* `docs/design/pytest-waves-architecture-review.md`: the 2026-12-01 review of candidate additions to the architecture. Section 6 lists what to verify during implementation; section 9 records what each stage verified.
* `docs/design/pytest-waves-architecture-plan.md`: the record of how the documents were written, the verification methods and the release preparation.

## When implementing

* Put code in `src/pytest_waves/` and tests in `tests/`.
* Set up the test environment with the target versions in section 6 of the plan document: install with `pip install -e . pytest-xdist`, then run the tests with `python -m pytest`. A run of the tests passes only when every test passed and none was skipped: a configuration file of pytest in the temporary directory of the run (that of the system, or pytest's `--basetemp`) or in a directory above it skips four cases, so give the run a temporary directory with no such file in it or above it, through `TMPDIR` or `--basetemp`, or remove the file. Without pytest-xdist, the tests do not start.
* Implement in the order given in section 7 of the architecture document. For each stage, first write the stage's tests from section 6 (see the table in section 7). A stage is finished only when those tests pass and the mutation check below has been run, with every undetected change handled.
* A change to the public interface, or to behavior that users see, adds an entry to the unreleased section at the top of `CHANGELOG.md` in the same commit. "When releasing" moves these entries under the new version.
* Do not add behavior that has no basis in the concept document or in a settled decision. If the implementation needs such behavior, the user decides. Until then, implement the simplest behavior, record it in the open items list as undecided together with the alternatives, and list it under the decisions in the stage report. Adding a public name (a setting, a marker, an option, or a report attribute with its keys and values) or contradicting a settled rule is not done this way: stop and ask, as for a wrong assumption below.
* Statements marked "verified from source" in the architecture document have not been confirmed by running the code. Confirm them with functional tests in an environment where pytest-xdist is installed.
* If running shows that a "verified from source" assumption is wrong, stop the work that relies on it and report what was assumed, what the run showed, the places to fix, a proposed fix and why the rest of the work does not rely on it. Work that does not rely on it may be finished and committed, but do not change the wrong statements until the user decides. Then fix the documents, the tests and the code, in that order. A missed condition counts as wrong.
* Use the mutation check to determine whether the tests detect changes in the implementation. `python tests/mutation_check.py` runs the tests against copies of the implementation, each of which breaks one rule. Run it after the stage's tests pass. Handle every change that goes undetected in one of three ways: if the behavior it breaks is in the documents, add a test; if it is not, remove the code; if the change does not change behavior, remove the entry. When you change the code, update the script's list to match: `python -B tests/mutation_list.py` says whether every entry applies exactly once and compiles, and CI runs it at every push. A full run takes about 37 hours on the four machines of the check, in parts (`--part`), each with a control run of its own; pass words from the entry names to run only the matching entries. In a full check a verdict belongs to an entry, not to a part: section 6 of the plan document says when the check has passed for a commit and gives its procedure, in which `python -B tests/mutation_machines.py` has several machines work through the parts, `python tests/mutation_part.py` runs each part and keeps a record of it, `python -B tests/mutation_records.py` reads the records, and `python -B tests/mutation_list.py COMMIT` compares the code with that of an earlier commit. Before a commit that changes the code, a test or the list, once all tests have passed on the same files, run the sweep, `python -B tests/mutation_sweep.py --known FILE ...`. It runs each entry only against tests that failed under it before, which it reads from the files FILE (the output of earlier runs) and from the records of full checks in the repository, and takes minutes; an entry without such a test runs against all tests. It is no part of a full check (section 6 of the plan document). Run the check on Linux or macOS: on Windows nothing interrupts a run that hangs, so the check would hang at the first change that makes a run hang. `tests/mutation_part.py` needs Linux and `setpriv` of util-linux.

## When reviewing a stage

* Review the commits after the last one that applied review decisions.
* In the test environment of section 6 of the plan document, run the three document scripts (see "When changing the documents"), `python -m pytest` and the entries of the mutation check for the code that changed.
* Check each statement that the stage marks "verified by running", and each behavior of pytest-xdist that the new code relies on, against the source of the lowest supported release, of the latest release and of the development version of pytest-xdist. Include what the tests do not reach, such as the order of events between the threads that receive the workers' events and the controller's loop. Judge such an order against the rules in the documents, not against the implementation's own definitions.
* Reproduce a suspected order deterministically. When the finding is fixed, keep the reproduction as a test. Record an accepted limit without a test, and do not assert it in a test that reaches its moment.
* If the order can be reached only by holding a thread of pytest-xdist or execnet, such as the one that receives a worker's events, bring about by fault injection the state that pytest-waves reads at that moment, and let the rest happen for real, as the stage 4 tests drop a verdict and leave the workers as they are. Record what else differs from the real order and why that does not change what pytest-waves does.
* In the report, give each error with the rule it breaks and a scenario, confirm or reject each decision that the stage report asks for, and where the user decides, give the options with a recommendation.

## When releasing

* Version numbers (open item 14): until 1.0.0, the public interface (the README's settings, markers, options and report attributes) may still change. A release that fixes bugs raises the last number (0.1.1); one that changes the public interface raises the middle number (0.2.0). 1.0.0 follows once pytest-waves has been used in real projects, including parallel runs with pytest-xdist, without needing a change to the public interface.
* To prepare a release:
  1. Raise `version` in `pyproject.toml`.
  2. Move the changelog's unreleased entries under the new version with its date. The date of a release is its date in UTC, the time zone in which PyPI records uploads (open item 15).
  3. Run the three document scripts (see "When changing the documents"), `python -m pytest` and the packaging checks in section 6 of the plan document.
* To publish a release (open item 15):
  1. Prepare the release as above, review it and bring main to it. If the release will happen on a later UTC date than the changelog says, correct the date before pushing the tag; that is a commit to review.
  2. Make an annotated tag on the reviewed commit on main, `git tag -a v<version> -m "pytest-waves <version>"`, so that the tag records who made it and when, and push it. The tag starts the release workflow, `.github/workflows/release.yml` (section 6 of the plan document).
  3. Wait for the tests and checks of the release workflow. Then the required reviewer of the environment `pypi`, the user, approves the upload, which starts after the approval. Only the user approves an upload: an agent working with the user's account never approves it, though GitHub would let it.
  4. Check the release: install `pytest-waves==<version>` from PyPI into a fresh environment together with pytest-xdist, and run `python -m pytest` from the repository at the tag. Check the release through PyPI's APIs, as section 8 of the plan document records for 0.1.0: the files and their hashes, the attestations, the license, the links, and the description rendered with readme_renderer. The user looks at the PyPI page in a browser. PyPI shows automated clients a challenge, and an agent does not try to get around it.
  5. Make the GitHub release of the existing tag with `gh release create v<version> --verify-tag --title "pytest-waves <version>" --notes-file <notes>`: `--verify-tag` stops `gh` instead of creating a tag, and a tag is never created this way. The notes are the changelog entry of the version and its PyPI link, `https://pypi.org/project/pytest-waves/<version>/`. Check that it shows as the latest release (`gh release list --json tagName,isLatest`).
  6. Record the release in section 8 of the plan document: its date, the run of the release workflow, the versions the check ran with and its GitHub release.
* If the release workflow fails, stop and report. A tag is not moved, deleted or recreated without a decision. PyPI does not accept a file name twice, even after the file is deleted, so a fix to an uploaded file needs a new version.

## When changing the documents

Every step is required.

1. Before changing anything, find every place that states the same thing. Search the whole repository; the concept document, the architecture document, the open items list, the README and the scripts are only examples. A list of places in the request does not replace this search.
2. After the change, run the following. All of them must pass.
   * `python docs/design/check_docs.py`: the references and quotations between the documents.
   * `python docs/design/verify_interface.py`: the README's public names and examples, and the names used in the design documents.
   * `python docs/design/verify_order_hook.py`: the rules of the sequential run.
   * `python -m pytest`, when the README changed: a test runs the README's example with the plugin.
3. The README describes what pytest-waves does, the whole public interface (every setting, marker, option and report attribute, with its rules), what it does not do, the supported versions and how to install it, and nothing internal. Write in it only what a user needs, and change an existing sentence rather than add one where that is enough. Neither the README nor the architecture document has a line limit (section 7 of the plan document); write in the architecture document only what has a basis (a concept section or an open item number).
4. Do not delete reversed decisions or rejected alternatives. Keep them in the open items list; those about how the documents are written and kept (such as line limits or the repository layout) are kept in the plan document.

When a new procedure (an order of steps, a script, a verification method) comes up, document it and keep it in the repository.
