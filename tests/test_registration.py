"""The installed plugin is known to pytest under the name ``waves``."""


def test_plugin_is_registered_as_waves(pytestconfig):
    assert pytestconfig.pluginmanager.hasplugin("waves")


def test_plugin_can_be_blocked_by_its_name(pytester):
    assert pytester.parseconfig().pluginmanager.hasplugin("waves")
    assert not pytester.parseconfig("-p", "no:waves").pluginmanager.hasplugin("waves")
