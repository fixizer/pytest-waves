"""Wave and group of each test (architecture section 2, "Classification").

The tests read them from the plan, which lists every wave with its groups and
every group with its tests (section 6, "Plan: output").
"""
from __future__ import annotations


def test_wave_is_the_closest_marker_or_the_default(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = install web cleanup
        waves_default = web
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave("install")


            def test_module():
                pass


            @pytest.mark.wave("cleanup")
            def test_function():
                pass


            @pytest.mark.wave("web")
            class TestClass:
                def test_class(self):
                    pass

                @pytest.mark.wave("cleanup")
                def test_method(self):
                    pass
        """,
        test_b="""
            def test_default():
                pass
        """,
    )

    assert run("--waves-plan").plan == {
        "install": [("test_a.py", ["test_a.py::test_module"])],
        "web": [
            ("test_a.py", ["test_a.py::TestClass::test_class"]),
            ("test_b.py", ["test_b.py::test_default"]),
        ],
        "cleanup": [("test_a.py", ["test_a.py::test_function", "test_a.py::TestClass::test_method"])],
    }


def test_group_is_the_module_by_default(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = first second
        waves_default = first
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            def test_a1():
                pass


            class TestA:
                def test_a2(self):
                    pass


            @pytest.mark.wave("second")
            def test_a3():
                pass


            @pytest.mark.wave_group(by="module")
            def test_a4():
                pass
        """,
        test_b="""
            def test_b1():
                pass
        """,
    )

    # The tests of a module that are in a different wave form a different group.
    assert run("--waves-plan").plan == {
        "first": [
            ("test_a.py", ["test_a.py::test_a1", "test_a.py::TestA::test_a2", "test_a.py::test_a4"]),
            ("test_b.py", ["test_b.py::test_b1"]),
        ],
        "second": [("test_a.py", ["test_a.py::test_a3"])],
    }


def test_group_by_name_spans_modules(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = first second
        waves_default = first
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group("database")
            def test_a1():
                pass


            def test_a2():
                pass


            @pytest.mark.wave("second")
            @pytest.mark.wave_group("database")
            def test_a3():
                pass
        """,
        test_b="""
            import pytest

            pytestmark = pytest.mark.wave_group("database")


            def test_b1():
                pass
        """,
    )

    # The same name in a different wave is a different group.
    assert run("--waves-plan").plan == {
        "first": [
            ("named group database", ["test_a.py::test_a1", "test_b.py::test_b1"]),
            ("test_a.py", ["test_a.py::test_a2"]),
        ],
        "second": [("named group database", ["test_a.py::test_a3"])],
    }


def test_group_named_like_a_module_is_not_the_group_of_the_module(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            def test_a1():
                pass
        """,
        test_b="""
            import pytest


            @pytest.mark.wave_group("test_a.py")
            def test_b1():
                pass
        """,
    )

    assert run("--waves-plan").plan == {
        "main": [
            ("test_a.py", ["test_a.py::test_a1"]),
            ("named group test_a.py", ["test_b.py::test_b1"]),
        ],
    }


def test_group_by_class(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave_group(by="class")


            def test_outside():
                pass


            class TestOne:
                def test_1(self):
                    pass

                @pytest.mark.parametrize("value", ["a::b"])
                def test_2(self, value):
                    pass


            class TestTwo:
                def test_3(self):
                    pass


            def test_outside_too():
                pass
        """,
    )

    # Functions outside a class are grouped by module.
    assert run("--waves-plan").plan == {
        "main": [
            ("test_a.py", ["test_a.py::test_outside", "test_a.py::test_outside_too"]),
            ("test_a.py::TestOne", ["test_a.py::TestOne::test_1", "test_a.py::TestOne::test_2[a::b]"]),
            ("test_a.py::TestTwo", ["test_a.py::TestTwo::test_3"]),
        ],
    }


def test_group_by_class_is_the_class_that_holds_the_test(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest


            @pytest.mark.wave_group(by="class")
            class TestOuter:
                def test_1(self):
                    pass

                class TestInner:
                    def test_2(self):
                        pass

                def test_3(self):
                    pass


            @pytest.mark.wave_group("named")
            class TestNamed:
                def test_4(self):
                    pass

                class TestInner:
                    def test_5(self):
                        pass
        """,
    )

    # A nested class is a group of its own, just as it is a unit of its own for
    # pytest-xdist's --dist loadscope.  A group name on the outer class keeps the class together.
    assert run("--waves-plan").plan == {
        "main": [
            ("test_a.py::TestOuter", ["test_a.py::TestOuter::test_1", "test_a.py::TestOuter::test_3"]),
            ("test_a.py::TestOuter::TestInner", ["test_a.py::TestOuter::TestInner::test_2"]),
            ("named group named", ["test_a.py::TestNamed::test_4", "test_a.py::TestNamed::TestInner::test_5"]),
        ],
    }


def test_group_by_function(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave_group(by="function")


            @pytest.mark.parametrize("value", ["plain", "a::b", "c[d]"])
            def test_cases(value):
                pass


            def test_single():
                pass


            class TestClass:
                @pytest.mark.parametrize("value", [1, 2])
                def test_method(self, value):
                    pass
        """,
    )

    # The parametrized cases of one function form one group.
    assert run("--waves-plan").plan == {
        "main": [
            (
                "test_a.py::test_cases",
                ["test_a.py::test_cases[plain]", "test_a.py::test_cases[a::b]", "test_a.py::test_cases[c[d]]"],
            ),
            ("test_a.py::test_single", ["test_a.py::test_single"]),
            (
                "test_a.py::TestClass::test_method",
                ["test_a.py::TestClass::test_method[1]", "test_a.py::TestClass::test_method[2]"],
            ),
        ],
    }


def test_group_is_set_by_the_closest_marker(pytester, run):
    pytester.makeini(
        """
        [pytest]
        waves = main
        waves_default = main
        """
    )
    pytester.makepyfile(
        test_a="""
            import pytest

            pytestmark = pytest.mark.wave_group("module-wide")


            def test_module():
                pass


            @pytest.mark.wave_group(by="class")
            class TestClass:
                def test_class(self):
                    pass

                @pytest.mark.wave_group(by="function")
                def test_method(self):
                    pass
        """,
    )

    assert run("--waves-plan").plan == {
        "main": [
            ("named group module-wide", ["test_a.py::test_module"]),
            ("test_a.py::TestClass", ["test_a.py::TestClass::test_class"]),
            ("test_a.py::TestClass::test_method", ["test_a.py::TestClass::test_method"]),
        ],
    }
