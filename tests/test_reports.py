"""The attribute report.waves (architecture section 6, "Report attribute"; open item 19).

Every report of a test that pytest-waves classified, setup, call and
teardown, carries the attribute waves: the wave of the test, its group with
the kind and the key, and the skip, which is None except on the setup report
of a test that pytest-waves skips.  There it holds the kind of the skip,
"blocked" or "stopped", and its cause, a place: a wave, a group or None and a
test or None.  A block is caused by a wave, the one that the skip reason
names; a stop by the first failed test of the group, given with its wave and
group.  The value is a new dict for each report, built of dict, str and None
only, with every name a plain str.

The tests here hold in both ways of running.  In a parallel run, the reports
are those that the controller rebuilt from what the workers sent, so the
values below are also those that reach the controller.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ElementTree

import pytest

pytestmark = pytest.mark.parametrize("run", ["sequential", "parallel"], indirect=True)


def value(wave: str, kind: str, key: str) -> dict[str, object]:
    """The attribute of the reports of a test of this wave and group, without a skip."""
    return {"wave": wave, "group": {"kind": kind, "key": key}, "skip": None}


def blocked(wave: str) -> dict[str, object]:
    """The skip of a test of a wave that ``wave`` blocked."""
    return {"kind": "blocked", "cause": {"wave": wave, "group": None, "test": None}}


def stopped(wave: str, kind: str, key: str, test: str) -> dict[str, object]:
    """The skip of a test whose group, of this wave, kind and key, stopped when ``test`` failed."""
    return {"kind": "stopped", "cause": {"wave": wave, "group": {"kind": kind, "key": key}, "test": test}}


def assert_attributes(result, values: dict[str, dict[str, object]], skips: dict[str, dict[str, object]] = {}) -> None:
    """Every report of each test carries the value of the test; the setup report of a test in ``skips`` its skip.

    Every value is built of dict, str and None only, each dict is a new one,
    so no two reports share one, and the group of a cause is not the group
    at the top.
    """
    assert {nodeid for nodeid, _ in result.attributes} == set(values)
    for (nodeid, when), attribute in result.attributes.items():
        expected = dict(values[nodeid], skip=skips.get(nodeid) if when == "setup" else None)
        assert attribute == expected, (nodeid, when)
    dicts = []
    for attribute in result.attributes.values():
        dicts += plain_dicts(attribute)
        if attribute["skip"] is not None:
            assert attribute["skip"]["cause"]["group"] is not attribute["group"]
    assert len({id(d) for d in dicts}) == len(dicts), "a dict is shared between reports or keys"


def plain_dicts(value: object) -> list[dict]:
    """The dicts that make up ``value``, after checking that it is built of dict, str and None only."""
    if value is None or type(value) is str:
        return []
    assert type(value) is dict, repr(value)
    dicts = [value]
    for key, item in value.items():
        assert type(key) is str, repr(key)
        dicts += plain_dicts(item)
    return dicts


def test_every_report_carries_the_wave_and_the_group_of_its_test(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b\n")
    # Notes it if a collection report carries the attribute, in the process that collects.
    pytester.makeconftest(
        """
        import pathlib


        def pytest_collectreport(report):
            if hasattr(report, "waves"):
                pathlib.Path(__file__).with_name("collection-report-with-waves").touch()
        """
    )
    pytester.makepyfile(
        test_module="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_plain():
                pass


            @pytest.mark.skip(reason="mine")
            def test_skip_mark():
                pass


            def test_skip_call():
                pytest.skip("mine")


            @pytest.mark.xfail
            def test_xfail():
                assert False
        """,
        test_classes="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group(by="class")]


            def test_outside():
                pass


            class TestOuter:
                def test_outer(self):
                    pass

                class TestInner:
                    def test_inner(self):
                        pass
        """,
        test_functions="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group(by="function")]


            @pytest.mark.parametrize("case", [1, 2])
            def test_case(case):
                pass
        """,
        test_named_1="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("shared")]


            def test_named_1():
                pass
        """,
        test_named_2="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("shared")]


            def test_named_2():
                pass
        """,
        test_named_b="""
            import pytest

            pytestmark = [pytest.mark.wave("b"), pytest.mark.wave_group("shared")]


            def test_named_b():
                pass
        """,
    )

    result = run("--junitxml=junit.xml")

    # The kinds and keys of the groups: a module; with by="class" a class, a nested class and the
    # functions outside a class, which form the group of their module; a function with its
    # parametrized cases; a name over two modules, and the same name in another wave, which is
    # another group.  The user's own skips and expected failures carry no skip.
    assert result.ret == pytest.ExitCode.OK
    assert result.outcomes["test_module.py::test_skip_mark"] == "skipped"
    assert result.outcomes["test_module.py::test_skip_call"] == "skipped"
    assert result.outcomes["test_module.py::test_xfail"] == "xfailed"
    module = value("a", "module", "test_module.py")
    assert_attributes(
        result,
        {
            "test_module.py::test_plain": module,
            "test_module.py::test_skip_mark": module,
            "test_module.py::test_skip_call": module,
            "test_module.py::test_xfail": module,
            "test_classes.py::test_outside": value("a", "module", "test_classes.py"),
            "test_classes.py::TestOuter::test_outer": value("a", "class", "test_classes.py::TestOuter"),
            "test_classes.py::TestOuter::TestInner::test_inner": value(
                "a", "class", "test_classes.py::TestOuter::TestInner"
            ),
            "test_functions.py::test_case[1]": value("a", "function", "test_functions.py::test_case"),
            "test_functions.py::test_case[2]": value("a", "function", "test_functions.py::test_case"),
            "test_named_1.py::test_named_1": value("a", "name", "shared"),
            "test_named_2.py::test_named_2": value("a", "name", "shared"),
            "test_named_b.py::test_named_b": value("b", "name", "shared"),
        },
    )
    # No collection report carries it, and JUnit XML, built from chosen parts of the reports, stays as it is.
    assert not (pytester.path / "collection-report-with-waves").exists()
    assert result.collection_attributes == [result.NO_ATTRIBUTE] * len(result.collection_attributes)
    junit = ElementTree.parse(pytester.path / "junit.xml").getroot()
    assert len(junit.findall(".//testcase")) == 12
    assert junit.findall(".//properties") == []


def test_setup_report_of_a_blocked_test_carries_the_wave_that_caused_the_block(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b c d\nwaves_continue_on_failure = a\n")
    tests = {
        "a": ("", "assert False"),
        "b": ("", "assert False"),
        "c": ('@pytest.mark.skipif(True, reason="mine")', "pass"),
        "d": ('@pytest.mark.xfail(run=False, reason="mine")', "pass"),
    }
    pytester.makepyfile(
        **{
            f"test_{wave}": f"""
                import pytest

                pytestmark = pytest.mark.wave("{wave}")


                {marker}
                def test_{wave}():
                    {body}
            """
            for wave, (marker, body) in tests.items()
        }
    )

    result = run()

    # Wave a fails but continues on failure, so b runs and fails.  b blocks c, and d in a cascade.
    # The cause of both blocks is b, the first failed wave among the waves without continue on
    # failure: the wave that the skip reason names, with neither a group nor a test.  The blocked
    # tests have a marker of their own by which pytest would not run them, and the block comes
    # first.  The teardown reports of the skipped tests carry no skip.
    assert result.outcomes == {
        "test_a.py::test_a": "failed",
        "test_b.py::test_b": "failed",
        "test_c.py::test_c": "skipped",
        "test_d.py::test_d": "skipped",
    }
    assert result.skip_reasons == {
        "test_c.py::test_c": "wave 'c' is blocked: wave 'b' failed",
        "test_d.py::test_d": "wave 'd' is blocked: wave 'b' failed",
    }
    assert_attributes(
        result,
        {f"test_{wave}.py::test_{wave}": value(wave, "module", f"test_{wave}.py") for wave in "abcd"},
        {"test_c.py::test_c": blocked("b"), "test_d.py::test_d": blocked("b")},
    )


def test_setup_report_of_a_test_that_a_stopped_group_skips_carries_the_first_failed_test(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    pytester.makepyfile(
        test_module="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group(by="module", stop_on_failure=True)]


            @pytest.fixture
            def broken():
                raise RuntimeError("setup")


            def test_1():
                pass


            def test_2(broken):
                pass


            @pytest.mark.skipif(True, reason="mine")
            def test_3():
                pass
        """,
        test_class="""
            import pytest


            @pytest.mark.wave("a")
            @pytest.mark.wave_group(by="class", stop_on_failure=True)
            class TestStops:
                def test_1(self):
                    assert False

                @pytest.mark.skip(reason="mine")
                def test_2(self):
                    pass
        """,
        test_named_1="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("named", stop_on_failure=True)]


            @pytest.fixture
            def breaks_in_its_teardown():
                yield
                raise RuntimeError("teardown")


            def test_first(breaks_in_its_teardown):
                pass
        """,
        test_named_2="""
            import pytest

            pytestmark = [pytest.mark.wave("a"), pytest.mark.wave_group("named", stop_on_failure=True)]


            @pytest.mark.xfail(run=False, reason="mine")
            def test_second():
                pass
        """,
    )

    result = run()

    # Three groups stop, after a failure in setup (by module), in call (by class) and in teardown (by
    # name, over two modules).  The cause of each skip is the first failed test, with its wave and
    # its group, which are those of the skipped test.  The skipped tests have a marker of their own
    # by which pytest would not run them, and the stop comes first.
    assert result.outcomes == {
        "test_class.py::TestStops::test_1": "failed",
        "test_class.py::TestStops::test_2": "skipped",
        "test_module.py::test_1": "passed",
        "test_module.py::test_2": "error",
        "test_module.py::test_3": "skipped",
        "test_named_1.py::test_first": "passed, error",
        "test_named_2.py::test_second": "skipped",
    }
    by_class = ("a", "class", "test_class.py::TestStops")
    by_module = ("a", "module", "test_module.py")
    by_name = ("a", "name", "named")
    assert_attributes(
        result,
        {
            "test_class.py::TestStops::test_1": value(*by_class),
            "test_class.py::TestStops::test_2": value(*by_class),
            "test_module.py::test_1": value(*by_module),
            "test_module.py::test_2": value(*by_module),
            "test_module.py::test_3": value(*by_module),
            "test_named_1.py::test_first": value(*by_name),
            "test_named_2.py::test_second": value(*by_name),
        },
        {
            "test_class.py::TestStops::test_2": stopped(*by_class, "test_class.py::TestStops::test_1"),
            "test_module.py::test_3": stopped(*by_module, "test_module.py::test_2"),
            "test_named_2.py::test_second": stopped(*by_name, "test_named_1.py::test_first"),
        },
    )


def test_test_of_a_blocked_wave_whose_group_has_stopped_carries_the_block(pytester, run):
    pytester.makeini("[pytest]\nwaves = a b c\n")
    group = 'pytest.mark.wave_group("g", stop_on_failure=True)'
    pytester.makepyfile(
        test_m0="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_x1():
                pass


            def test_x2():
                pass
        """,
        test_m1=f"""
            import pytest


            @pytest.fixture(scope="module")
            def resource():
                yield
                raise RuntimeError("teardown of the module")


            @pytest.mark.wave("a")
            def test_a1(resource):
                assert False


            @pytest.mark.wave("b")
            @{group}
            def test_b1():
                pass
        """,
        test_m2=f"""
            import pytest


            @pytest.mark.wave("b")
            @{group}
            def test_b2():
                pass
        """,
        test_m3="""
            import pytest


            @pytest.mark.wave("c")
            def test_c1():
                pass
        """,
    )

    result = run()

    # As in the test of the reason (test_stop.py): test_a1 fails and blocks wave b, and the error in
    # the teardown of test_b1 stops group g, so test_b2 is both blocked and stopped.  Its setup
    # report carries the block, as its reason does.  The report of that error carries no skip.  Wave c
    # is blocked by wave a as well: the error does not make the blocked wave b a failed one.
    assert result.outcomes["test_m1.py::test_b1"] == "skipped, error"
    assert result.outcomes["test_m2.py::test_b2"] == "skipped"
    assert_attributes(
        result,
        {
            "test_m0.py::test_x1": value("a", "module", "test_m0.py"),
            "test_m0.py::test_x2": value("a", "module", "test_m0.py"),
            "test_m1.py::test_a1": value("a", "module", "test_m1.py"),
            "test_m1.py::test_b1": value("b", "name", "g"),
            "test_m2.py::test_b2": value("b", "name", "g"),
            "test_m3.py::test_c1": value("c", "module", "test_m3.py"),
        },
        {test: blocked("a") for test in ("test_m1.py::test_b1", "test_m2.py::test_b2", "test_m3.py::test_c1")},
    )


@pytest.mark.parametrize("bases", ["enum.StrEnum", "str, enum.Enum"])
def test_names_given_as_subclasses_of_str_are_plain_strings(pytester, run, bases):
    pytester.makeini("[pytest]\nwaves = a\n")
    pytester.makepyfile(
        test_enum=f"""
            import enum

            import pytest


            class Wave({bases}):
                A = "a"


            class Group({bases}):
                G = "g"


            pytestmark = [pytest.mark.wave(Wave.A), pytest.mark.wave_group(Group.G, stop_on_failure=True)]


            def test_1():
                assert False


            def test_2():
                pass
        """
    )

    result = run()

    # The markers take members of such enums, subclasses of str, as the names of the wave and of the
    # group.  In the attribute they are plain strings with the characters of the names, also in the
    # cause of the stop: a subclass of str would make a worker fail at its first report, since execnet
    # cannot send it, and no test would be reported.  For a member of an enum.Enum with str as its
    # other base, str() gives "Wave.A", so the characters have to be taken from the str itself.  The
    # failure of test_1 stops the group, so the run ends with exit code 1.
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    assert result.outcomes == {"test_enum.py::test_1": "failed", "test_enum.py::test_2": "skipped"}
    assert_attributes(
        result,
        {"test_enum.py::test_1": value("a", "name", "g"), "test_enum.py::test_2": value("a", "name", "g")},
        {"test_enum.py::test_2": stopped("a", "name", "g", "test_enum.py::test_1")},
    )


def test_wrapper_of_makereport_in_the_root_conftest_finds_the_attribute(pytester, run):
    pytester.makeini("[pytest]\nwaves = a\n")
    # A plain wrapper, registered before the plugin of pytest-waves, notes what it finds on each
    # report when it resumes.  It runs in the process that runs the test.
    pytester.makeconftest(
        """
        import json
        import pathlib

        import pytest


        @pytest.hookimpl(wrapper=True)
        def pytest_runtest_makereport(item, call):
            report = yield
            found = pathlib.Path(__file__).with_name(f"found-{item.name}-{call.when}")
            found.write_text(json.dumps(getattr(report, "waves", None)))
            return report
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave("a")


            def test_1():
                pass
        """
    )

    result = run()

    # The wrapper of pytest-waves is trylast, so it resumes before every plain wrapper, also one
    # registered before it, as this one is, which finds the attribute when it resumes.  A trylast
    # wrapper registered after the plugin of pytest-waves would resume before it and find none: an
    # accepted limit, which no test asserts (open item 19).
    assert result.outcomes == {"test_a.py::test_1": "passed"}
    for when in ("setup", "call", "teardown"):
        found = json.loads((pytester.path / f"found-test_1-{when}").read_text())
        assert found == value("a", "module", "test_a.py"), when


@pytest.mark.parametrize("left_alone", [True, False], ids=["left alone", "turned off"])
def test_reports_of_a_run_that_is_left_alone_or_turned_off_carry_no_attribute(pytester, run, left_alone):
    if left_alone:
        pytester.makeini("[pytest]\n")
        marker = ""
    else:
        pytester.makeini("[pytest]\nwaves = a\n")
        marker = 'pytestmark = pytest.mark.wave("a")'
    pytester.makepyfile(
        test_a=f"""
            import pytest

            {marker}


            def test_1():
                pass


            def test_2():
                pytest.skip("mine")
        """
    )

    result = run() if left_alone else run("--no-waves")

    assert result.outcomes == {"test_a.py::test_1": "passed", "test_a.py::test_2": "skipped"}
    # The reports do not have the attribute at all: with the value None, a plugin that writes every attribute of a
    # report, such as pytest-reportlog, would write it.
    assert len(result.attributes) == 6  # setup, call and teardown of each test
    assert result.attributes == dict.fromkeys(result.attributes, result.NO_ATTRIBUTE)
    assert result.collection_attributes == [result.NO_ATTRIBUTE] * len(result.collection_attributes)
