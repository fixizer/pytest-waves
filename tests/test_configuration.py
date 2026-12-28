"""Configuration (architecture section 6, "Configuration").

The six configuration errors end the run during collection.  A run that uses
no setting and no marker is left alone, and so is every run with --no-waves.

In a parallel run the workers collect the tests.  Each of them finds the
configuration error, and the controller ends the run with it before any test
runs.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)

DECLARED = """
    [pytest]
    waves = install web
    waves_default = web
"""
NOTHING = """
    [pytest]
"""
MISTYPED = "[pytest]\nwaves = install web\nwaves_default = wbe\n"
MISTYPED_CONTINUE = "[pytest]\nwaves = install web\nwaves_default = web\nwaves_continue_on_failure = web wbe\n"
PLAIN = """
    def test_one():
        pass
"""
TEST = "test_it.py::test_one"

#: The test has no marker of its own, and neither has the class that holds it.  The marker of the module, or that of the
#: class around that class, assigns the test a wave or a group all the same, so a run without any setting is not left
#: alone.  Otherwise the marker would have no effect, and nothing would say so.
MARKED_MODULE = """
    import pytest

    pytestmark = pytest.mark.wave("install")


    class TestIt:
        def test_one(self):
            pass
"""
MARKED_CLASS = """
    import pytest


    @pytest.mark.wave_group("database")
    class TestIt:
        class TestInner:
            def test_one(self):
                pass
"""


def marked(*markers: str) -> str:
    """A module with one test that carries the markers."""
    lines = ["import pytest", "", "", *(f"@pytest.mark.{marker}" for marker in markers), "def test_one():", "    pass"]
    return "\n".join(lines)


DECLARED_TWICE = {
    "apart": ("[pytest]\nwaves = install web install\nwaves_default = web\n", PLAIN, ["waves:", "'install'"]),
    "in a row, not the last": ("[pytest]\nwaves = web web install\nwaves_default = web\n", PLAIN, ["waves:", "'web'"]),
    "in a row": ("[pytest]\nwaves = install web web\nwaves_default = web\n", PLAIN, ["waves:", "'web'"]),
}

UNDECLARED_WAVE = {
    "marker": (DECLARED, marked('wave("instal")'), [TEST, "'instal'"]),
    "marker without any setting": (NOTHING, marked('wave("install")'), [TEST, "'install'"]),
    "marker of a module without any setting": (NOTHING, MARKED_MODULE, ["test_it.py::TestIt::test_one", "'install'"]),
    "waves_default": (MISTYPED, PLAIN, ["waves_default", "'wbe'"]),
    # The name is wrong whether or not a test needs the default.  An error only where one needs it would come late, with
    # the first such test that someone adds.
    "waves_default that no test needs": (MISTYPED, marked('wave("web")'), ["waves_default", "'wbe'"]),
    "waves_default without a selected test": (MISTYPED + "addopts = -k nothing\n", PLAIN, ["waves_default", "'wbe'"]),
    "waves_default without waves": ("[pytest]\nwaves_default = web\n", PLAIN, ["waves_default", "'web'"]),
    "waves_continue_on_failure, not the last": (
        MISTYPED_CONTINUE.replace("web wbe", "wbe web"),
        PLAIN,
        ["waves_continue_on_failure", "'wbe'"],
    ),
    "waves_continue_on_failure": (MISTYPED_CONTINUE, PLAIN, ["waves_continue_on_failure", "'wbe'"]),
    "waves_continue_on_failure without a selected test": (
        MISTYPED_CONTINUE + "addopts = -k nothing\n",
        PLAIN,
        ["waves_continue_on_failure", "'wbe'"],
    ),
    "waves_continue_on_failure without waves": (
        "[pytest]\nwaves_continue_on_failure = web\n",
        PLAIN,
        ["waves_continue_on_failure", "'web'"],
    ),
}

NO_WAVE = {
    "no default": ("[pytest]\nwaves = install web\n", PLAIN, [TEST, "waves_default"]),
    "only a wave_group marker": (NOTHING, marked('wave_group("database")'), [TEST, "waves_default"]),
    "only a wave_group marker of a class": (
        NOTHING,
        MARKED_CLASS,
        ["test_it.py::TestIt::TestInner::test_one", "waves_default"],
    ),
}


def written(marker: str) -> str:
    """A marker as an error gives it: made anew from its arguments, so with the quotes of repr()."""
    return marker.replace('"', "'")


WRONG_FORM = {
    marker: (DECLARED, marked(marker), [TEST, marker.partition("(")[0] + " marker", f"not {written(marker)}"])
    for marker in [
        "wave()",
        'wave("install", "web")',
        'wave(name="install")',
        'wave("install", group="database")',
        "wave(1)",
        "wave_group()",
        'wave_group("database", "cache")',
        'wave_group(name="database")',
        "wave_group(1)",
        'wave_group(by="clas")',
        'wave_group("database", by="class")',
        'wave_group(by="class", scope="module")',
        "wave_group(stop_on_failure=True)",
        'wave_group("database", stop_on_failure=1)',
        'wave_group(by="class", stop_on_failure="yes")',
        'wave_group("database", by="class", stop_on_failure=True)',
        # None is a value that the README does not show, not another way to leave the keyword out.
        "wave_group(by=None)",
        "wave_group(by=None, stop_on_failure=True)",
        'wave_group("database", stop_on_failure=None)',
        'wave_group(by="module", stop_on_failure=None)',
        'wave_group(by="class", stop_on_failure=None)',
        'wave_group(by="function", stop_on_failure=None)',
    ]
}

#: A group by function does not stop, whatever the value of the keyword.
STOP_BY_FUNCTION = {
    marker: (DECLARED, marked(marker), [TEST, 'by="function"', "stop_on_failure", written(marker)])
    for marker in ['wave_group(by="function", stop_on_failure=True)', 'wave_group(by="function", stop_on_failure=False)']
}


@pytest.mark.parametrize(
    "ini, source, message",
    [
        pytest.param(*case, id=f"{kind}: {name}")
        for kind, cases in [
            ("wave declared twice", DECLARED_TWICE),
            ("undeclared wave", UNDECLARED_WAVE),
            ("no wave", NO_WAVE),
            ("wrong form", WRONG_FORM),
            ("stop_on_failure with by=function", STOP_BY_FUNCTION),
        ]
        for name, case in cases.items()
    ],
)
def test_configuration_error_ends_the_run_during_collection(pytester, run, ini, source, message):
    pytester.makeini(ini)
    pytester.makepyfile(test_it=source)

    result = run()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.order == []
    # The error is reported once.  It names the test or the setting and what is wrong with it.
    assert len(result.errors) == 1
    assert all(part in result.errors[0] for part in message), result.errors[0]


#: Two tests of one group that disagree on stop_on_failure: test_one has it, test_two has not.
DISAGREE = {
    "a closer marker without the keyword": """
        import pytest

        pytestmark = pytest.mark.wave_group(by="module", stop_on_failure=True)


        def test_one():
            pass


        @pytest.mark.wave_group(by="module")
        def test_two():
            pass
    """,
    "a test without a marker": """
        import pytest


        @pytest.mark.wave_group(by="module", stop_on_failure=True)
        def test_one():
            pass


        def test_two():
            pass
    """,
    "False on one test": """
        import pytest


        @pytest.mark.wave_group("database", stop_on_failure=True)
        def test_one():
            pass


        @pytest.mark.wave_group("database", stop_on_failure=False)
        def test_two():
            pass
    """,
}


@pytest.mark.parametrize("source", DISAGREE.values(), ids=list(DISAGREE))
def test_tests_of_one_group_that_disagree_on_stop_on_failure_end_the_run(pytester, run, source):
    pytester.makeini(DECLARED)
    pytester.makepyfile(test_it=source)

    result = run()

    # The error names a test that has the keyword and one that has not.  Picking either value
    # would be a silent guess, as with a wave declared twice.
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert result.order == []
    assert len(result.errors) == 1
    assert all(part in result.errors[0] for part in ["test_it.py::test_one", "test_it.py::test_two", "stop_on_failure"])
    # Only the selected tests count.
    assert run("-k", "test_one").ret == pytest.ExitCode.OK


def test_tests_of_a_named_group_must_agree_across_modules(pytester, run):
    pytester.makeini(DECLARED)
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group("database", stop_on_failure=True)
            def test_a1():
                pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave_group("database")
            def test_b1():
                pass
        """,
    )

    result = run()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert len(result.errors) == 1
    assert "test_a.py::test_a1" in result.errors[0] and "test_b.py::test_b1" in result.errors[0]
    assert run("test_a.py").ret == pytest.ExitCode.OK


def test_groups_of_one_name_in_two_waves_need_not_agree(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\nwaves_continue_on_failure = a\n")
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("database", stop_on_failure=True)]


            def test_a1():
                assert False


            def test_a2():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = [pytest.mark.wave("b"), pytest.mark.wave_group("database")]


            def test_b1():
                assert False


            def test_b2():
                pass
        """,
    )

    result = run()

    # A group is its wave, its kind and its key, so the name stands for a group in each wave, and only the tests
    # of one group must agree.  The group of wave a stops at its failure, and that of wave b does not.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.errors == []
    assert result.outcomes == {
        "test_a.py::test_a1": "failed",
        "test_a.py::test_a2": "skipped",
        "test_b.py::test_b1": "failed",
        "test_b.py::test_b2": "passed",
    }


PLAIN_A = """
    def test_a1():
        pass


    def test_a2():
        pass
"""
FAILING_B = """
    def test_b1():
        assert False


    def test_b2():
        pass
"""
A1, A2, B1, B2 = "test_a.py::test_a1", "test_a.py::test_a2", "test_b.py::test_b1", "test_b.py::test_b2"


def test_run_without_settings_and_markers_is_left_alone(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makepyfile(test_a=PLAIN_A, test_b=FAILING_B)
    run()

    # The order after --ff is the one pytest gives without the plugin.  In a parallel run
    # pytest-xdist distributes the tests as it does without the plugin: with four tests
    # and two workers, the first two in that order go to one worker and the rest to the other.
    orders = [[A2, B2], [B1, A1]] if run.parallel else [[B1, A1, A2, B2]]
    assert run("--ff").worker_orders == run("--ff", "-p", "no:waves").worker_orders == orders


def test_names_of_the_markers_used_for_something_else_leave_the_run_alone(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makepyfile(
        **{
            "wave/test_it": PLAIN,
            "test_other": """
                import pytest


                @pytest.mark.parametrize("kind", ["wave_group"])
                def test_case(kind):
                    pass


                def test_attribute():
                    pass


                test_attribute.wave = "sine"
            """,
        }
    )

    result = run()

    # pytest keeps the names of the directories above a test, the id of a parametrized case and the attributes of the
    # function among the keywords of the test, beside the names of its markers.  No test has a wave or a wave_group
    # marker here, so pytest-waves does nothing: that the tests have no wave is no error, and their reports do not carry
    # the attribute waves.
    assert result.errors == []
    assert result.outcomes == {
        f"wave/{TEST}": "passed",
        "test_other.py::test_case[wave_group]": "passed",
        "test_other.py::test_attribute": "passed",
    }
    assert set(result.attributes.values()) == {result.NO_ATTRIBUTE}


def test_run_is_left_alone_also_where_a_plugin_replaces_the_classes_of_pytest(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makeconftest(
        """
        import functools

        import pytest


        def pytest_configure(config):
            for name in "Class", "Collector", "Directory", "File", "Function", "Item", "Module", "Session":
                own = getattr(pytest, name)
                config.add_cleanup(functools.partial(setattr, pytest, name, own))
                setattr(pytest, name, functools.partial(own))
        """
    )
    pytester.makepyfile(test_a=PLAIN_A, test_b=FAILING_B)

    # What stands there now is no class.  pytest-waves looks at each collector, and at the tests that are deselected, in every run.
    result = run("--deselect", A2)
    assert result.errors == []
    assert result.outcomes == {A1: "passed", B1: "failed", B2: "passed"}


def test_run_with_a_setting_is_not_left_alone(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(test_a=PLAIN_A, test_b=FAILING_B)
    run()

    # The same tests as above.  Now each module is a group and its tests stay together.
    # In a parallel run each group goes to a worker of its own.
    orders = [[A1, A2], [B1, B2]] if run.parallel else [[B1, B2, A1, A2]]
    assert run("--ff").worker_orders == orders


def test_markers_of_tests_that_are_not_selected_do_not_count(pytester, run):
    pytester.makeini(NOTHING)
    pytester.makepyfile(
        test_a="""
            import pytest


            def test_a1():
                pass


            @pytest.mark.wave("install")
            def test_a2():
                pass
        """,
        test_b=PLAIN_A.replace("test_a", "test_b"),
    )

    # The marker of one selected test is enough, also where the tests before it and after it have none.
    assert run().ret == pytest.ExitCode.USAGE_ERROR
    assert run("test_b.py").outcomes == {B1: "passed", B2: "passed"}
    assert run("-k", "not test_a2").outcomes == {A1: "passed", B1: "passed", B2: "passed"}


def test_no_waves_turns_ordering_blocking_and_errors_off(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = first second first
        waves_continue_on_failure = undeclared
        """
    )
    pytester.makepyfile(
        test_it="""
        import pytest


        @pytest.mark.wave("second")
        def test_1():
            pass


        @pytest.mark.wave("first")
        def test_2():
            assert False


        @pytest.mark.wave("second")
        def test_3():
            pass


        @pytest.mark.wave("undeclared")
        @pytest.mark.wave_group(by="nothing")
        def test_4():
            pass


        def test_5():
            pass
        """
    )
    tests = [f"test_it.py::test_{n}" for n in range(1, 6)]
    assert run().ret == pytest.ExitCode.USAGE_ERROR

    # The markers and the settings stay registered, so the strict options accept them.
    result = run("--no-waves", "--strict-markers", "--strict-config")

    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == dict(zip(tests, ["passed", "failed", "passed", "passed", "passed"]))
    # No test is moved: every process runs its tests in the order of the file.
    assert all(order == sorted(order) for order in result.worker_orders)
