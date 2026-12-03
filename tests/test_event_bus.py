import os

from interface_files.event_bus import NullEventBus, QtEventBus


class FailingUI:
    def update_on_close(self, game_name, platform_name):
        raise RuntimeError("boom")


class RecordingUI:
    def __init__(self):
        self.calls = []
        self.running = []

    def update_on_close(self, game_name, platform_name):
        self.calls.append((game_name, platform_name))

    def mark_game_running(self, game_name):
        self.running.append(game_name)


def test_game_closed_reaches_registered_ui():
    bus = QtEventBus()
    ui = RecordingUI()
    bus.ui_registry["steam"] = ui
    bus.notify_game_closed("steam", "a")
    assert ui.calls == [("a", "steam")]


def test_ui_error_on_close_is_logged_not_raised():
    bus = QtEventBus()
    bus.ui_registry["steam"] = FailingUI()
    bus._on_game_closed("steam", "a")


def test_register_ui_marks_games_already_running(store):
    for platform, game in [("steam", "a"), ("gog", "b")]:
        store.add_game(platform, game, f"/{game}")
        store.start_session(store.get_game(platform, game).id, "pc", pid=os.getpid())
    ui = RecordingUI()
    QtEventBus().register_ui("steam", ui)
    assert ui.running == ["a"]


def test_watcher_is_dropped_when_game_closes(store):
    store.add_game("steam", "a", "/a")
    store.start_session(store.get_game("steam", "a").id, "pc", pid=os.getpid())
    bus = QtEventBus()
    bus.register_ui("steam", RecordingUI())
    assert len(bus._watchers) == 1

    bus._on_game_closed("steam", "a")
    assert bus._watchers == {}


def test_unregister_ui_drops_only_that_platform():
    bus = QtEventBus()
    bus.ui_registry.update({"vieja": RecordingUI(), "otra": RecordingUI()})
    bus.unregister_ui("vieja")
    bus.unregister_ui("no_existe")  # no rompe
    assert list(bus.ui_registry) == ["otra"]


def test_closing_a_game_of_an_unregistered_platform_reaches_no_ui():
    bus = QtEventBus()
    ui = RecordingUI()
    bus.ui_registry["vieja"] = ui
    bus.unregister_ui("vieja")
    bus.notify_game_closed("vieja", "a")
    assert ui.calls == []


def test_null_bus_has_unregister_ui():
    NullEventBus().unregister_ui("steam")  # sin UI (--launch) no rompe


def test_game_failed_carries_the_reason():
    bus = QtEventBus()
    got = []
    bus.game_failed.connect(lambda *args: got.append(args))
    bus.notify_game_failed("steam", "a", "Wine no está disponible")
    assert got == [("steam", "a", "Wine no está disponible")]
    NullEventBus().notify_game_failed("steam", "a", "x")  # sin UI (--launch) no rompe


def test_game_compiling_is_emitted():
    bus = QtEventBus()
    got = []
    bus.game_compiling.connect(lambda *args: got.append(args))
    bus.notify_game_compiling("steam", "a")
    assert got == [("steam", "a")]
    NullEventBus().notify_game_compiling("steam", "a")  # sin UI (--launch) no rompe
