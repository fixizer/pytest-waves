# Working on pytest-waves

These are the procedures for working in this repository. Claude Code and human contributors follow the same procedures, and every rule below is mandatory.

## Documents

* `README.md`: the public interface. Describe the setting keys, markers and options here and nowhere else; other files only refer to them by the names the README uses.
* `docs/design/pytest-waves-concept.md`: the rules that pytest-waves must follow.
* `docs/design/pytest-waves-architecture.md`: the components and hooks that enforce the rules, the list of functional tests and the implementation order.
* `docs/design/pytest-waves-architecture-open-items.md`: the rationale for the decisions, the rejected alternatives and what was left out of the first release.
* `docs/design/pytest-waves-architecture-review.md`: the 2026-12-01 review of candidate additions to the architecture. Section 6 lists what to verify during implementation; section 9 records what each stage verified.
* `docs/design/pytest-waves-architecture-plan.md`: the record of how the documents were written, the verification methods and the release preparation.

## When implementing

* Put code in `src/pytest_waves/` and tests in `tests/`.
* Set up the test environment in a virtual environment: create it with `python -m venv .venv`, activate it, install with `pip install -e . pytest-xdist`, then run the tests with `python -m pytest`. Without pytest-xdist, the tests do not start. Section 6 of the plan document explains how to run them against other versions.
* Implement in the order given in section 7 of the architecture document. For each stage, first write the stage's tests from section 6 (the table in section 7 assigns them to stages). A stage is finished only when those tests pass.
* Do not add behavior that has no basis in the concept document or in a settled decision. If such behavior is needed, settle it in the documents first.
* Statements marked "verified from source" in the architecture document have not been confirmed by running the code. Confirm them with functional tests in an environment where pytest-xdist is installed.
* If running shows that a "verified from source" assumption is wrong, stop and report it. Fix the documents before the code.
* Use the mutation check to determine whether the tests detect changes in the implementation. `python tests/mutation_check.py` runs the tests against copies of the implementation, each of which breaks one rule. Run it after the stage's tests pass, and add tests for every change that goes undetected. When you change the code, update the script's list to match. A full run takes about 30 minutes; pass words from the entry names to run only the matching entries.

## When changing the documents

1. Before changing anything, find every place that states the same thing: the concept document, the architecture document, the open items list, the README and the scripts.
2. After the change, run the following. All of them must pass.
   * `python docs/design/check_docs.py`: the references and quotations between the documents.
   * `python docs/design/verify_interface.py`: the README's line count, public names and examples, and the names used in the design documents.
   * `python docs/design/verify_order_hook.py`: the rules of the sequential run.
   * `python -m pytest`, when the README changed: a test runs the README's example with the plugin.
3. Keep the README at 80 lines or fewer. The architecture document has no line limit, but write in it only what has a basis (a concept section or an open item number).
4. Do not delete reversed decisions or rejected alternatives. Keep them in the open items list.

When a new procedure (an order of steps, a script, a verification method) comes up, document it and keep it in the repository.
