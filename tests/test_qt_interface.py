import os
import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from helpers.games_launcher import GameLauncherController
from interface_files import qt_interface
from interface_files.ui_handler import init_event_bus


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bus(app, monkeypatch):
    bus = init_event_bus("Qt")
    monkeypatch.setattr(GameLauncherController(), "event_bus", bus)
    return bus


@pytest.fixture
def no_icons(monkeypatch):
    """Sin extraer íconos reales (no existen los ejecutables de prueba)."""
    from helpers import data_manager

    class Icons:
        def get_icon(self, path):
            return None

    monkeypatch.setattr(
        data_manager,
        "PlatformHandler",
        lambda: type("H", (), {"get": lambda s, k: Icons()})(),
    )


def _tab(store, platform="steam", games=("a", "b", "c")):
    store.add_platform(platform)
    for g in games:
        store.add_game(platform, g, f"/{g}")
    tab = qt_interface.PlatformTab(platform)
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data(platform)["grouped"]
    )
    return tab


def _names(tab):
    t = tab.games_tree
    return [t.topLevelItem(i).text(0) for i in range(t.topLevelItemCount())]


def _play(store, platform, game, seconds):
    sid = store.start_session(store.get_game(platform, game).id, "pc", pid=None)
    store.end_session(sid, seconds)


def test_enter_launches_selected_game(store, bus, no_icons, monkeypatch):
    tab = _tab(store)
    launched = []
    monkeypatch.setattr(tab, "launch_game", launched.append)
    tab._launch_selected()  # sin selección: nada
    tab.games_tree.setCurrentItem(tab._find_item_by_name("b"))
    tab._launch_selected()
    assert launched == ["b"]


def test_delete_key_asks_before_removing(store, bus, no_icons, monkeypatch):
    tab = _tab(store)
    asked = []
    monkeypatch.setattr(tab, "confirm_remove", lambda: asked.append(True))
    tab._confirm_remove_selected()  # sin selección: no pregunta
    tab.games_tree.setCurrentItem(tab._find_item_by_name("a"))
    tab._confirm_remove_selected()
    assert asked == [True]
    assert store.get_game("steam", "a").hidden is False


def test_closing_a_game_moves_it_to_the_top_and_refreshes_favorites(
    store, bus, no_icons
):
    tab = _tab(store)
    store.set_favorite("steam", "c", True)
    _play(store, "steam", "c", 3600)

    tab.update_on_close("c", "steam")

    assert _names(tab)[0] == "c"
    assert tab.detail_panel.current_game == "c"
    assert tab.detail_panel.name_label.text() == "c"
    assert tab.detail_panel.hours_label.text() == "1.0 hs"
    assert (
        "1.0 hs"
        in tab.favorites_panel._container.findChildren(
            qt_interface.QLabel, "favoriteGameHours"
        )[0].text()
    )


def test_detail_panel_refreshes_while_game_runs(store, bus, no_icons):
    tab = _tab(store)
    tab.detail_panel.show_game("a")
    sid = store.start_session(store.get_game("steam", "a").id, "pc", pid=os.getpid())
    store.update_session(sid, 7200)
    tab.detail_panel._refresh_if_running()
    assert tab.detail_panel.hours_label.text() == "2.0 hs"


def test_settings_window_toggles_multiple_games(store, bus):
    win = qt_interface.SettingsWindow(None)
    assert win.chk_multiple.isChecked() is True  # por defecto, permitido
    win.chk_multiple.setChecked(False)
    assert store.get_setting("allow_multiple_games") is False


def test_properties_dialog_renames_and_manages_folders(
    store, bus, no_icons, monkeypatch
):
    store.add_platform("steam")
    store.add_folder("steam", "/lib1")
    store.add_folder("steam", "/lib2")
    store.add_game("steam", "a", "/lib1/a")
    dlg = qt_interface.PlatformPropertiesDialog(None, "steam")
    assert [dlg.folder_list.item(i).text() for i in range(dlg.folder_list.count())] == [
        "/lib1",
        "/lib2",
    ]

    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes
    )
    dlg.folder_list.setCurrentRow(0)
    dlg._remove_folder()
    assert store.list_folders("steam") == ["/lib2"]
    assert store.list_games("steam") == []

    dlg.name_edit.setText("Steam Deck")
    dlg._rename()
    assert (dlg.changed, dlg.platform_name, store.list_platforms()) == (
        True,
        "Steam Deck",
        ["Steam Deck"],
    )


def test_main_window_restores_and_remembers_last_tab(store, bus, no_icons):
    win = qt_interface.MainWindow()  # DB vacía: no lanza la recarga en otro hilo
    for name in ("steam", "gog", "epic"):
        store.add_platform(name)
    store.set_setting("last_selected_tab", "gog")
    data = [
        qt_interface.DataManager().collect_platform_data(n)
        for n in store.list_platforms()
    ]

    win._on_reload_finished(data)
    assert win.tab_widget.tabText(win.tab_widget.currentIndex()) == "gog"

    win.tab_widget.setCurrentIndex(2)
    assert store.get_setting("last_selected_tab") == "epic"


def test_main_window_detects_games_launched_from_shortcuts(store, bus, no_icons):
    win = qt_interface.MainWindow()
    store.add_platform("steam")
    store.add_game("steam", "a", "/a")
    win._on_reload_finished([qt_interface.DataManager().collect_platform_data("steam")])

    store.start_session(store.get_game("steam", "a").id, "pc", pid=os.getpid())
    bus.watch_external()
    QApplication.processEvents()
    assert ("steam", "a") in win.sessions_bar.sessions

    bus.watch_external()  # no duplica watchers
    assert len(bus._watchers) == 1


def test_notes_are_saved_on_close(store, bus, no_icons, monkeypatch):
    tab = _tab(store)
    tab.detail_panel.show_game("a")

    def fake_exec(dlg):
        dlg.editor.setPlainText("pasar el jefe")
        return 0  # cerrado con la X

    monkeypatch.setattr(qt_interface.NotesDialog, "exec", fake_exec)
    tab.detail_panel._open_notes()
    assert store.get_game("steam", "a").notes == "pasar el jefe"


def test_settings_window_changes_theme(store, bus, app):
    win = qt_interface.SettingsWindow(None)
    ids = [win.theme_combo.itemData(i) for i in range(win.theme_combo.count())]
    assert {"cyberpunk", "claro", "nord"} <= set(ids)

    win.theme_combo.setCurrentIndex(ids.index("claro"))
    assert store.get_setting("theme") == "claro"
    assert "#f5f6f8" in app.styleSheet()  # fondo del tema claro


def _press_on(dialog, widget):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(1, 1),
        QPointF(1, 1),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dialog.eventFilter(widget, event)


def test_settings_window_closes_on_click_outside(store, bus, app):
    main = qt_interface.MainWindow()
    win = qt_interface.SettingsWindow(main)
    win.show()
    app.processEvents()

    _press_on(win, win.theme_combo)  # el selector de tema
    _press_on(win, win.theme_combo.view())  # su lista desplegable (otra ventana)
    _press_on(win, win.chk_multiple)
    assert win.isVisible()

    _press_on(win, main.tab_widget)  # la ventana principal: afuera
    assert not win.isVisible()


def test_click_outside_is_ignored_while_another_dialog_is_on_top(
    store, bus, app, monkeypatch
):
    main = qt_interface.MainWindow()
    win = qt_interface.SettingsWindow(main)
    win.show()
    other = qt_interface.QDialog(main)  # diálogo ajeno, modal, encima
    monkeypatch.setattr(qt_interface.QApplication, "activeModalWidget", lambda: other)
    _press_on(win, main.tab_widget)
    assert win.isVisible()


def test_tabs_have_no_close_button(store, bus):
    assert qt_interface.MainWindow().tab_widget.tabsClosable() is False


def test_game_list_is_flat_so_selection_is_a_side_line(store, bus, no_icons):
    tab = _tab(store)
    assert tab.games_tree.indentation() == 0
    assert tab.games_tree.rootIsDecorated() is False


def test_switching_games_fades_in_and_cleans_up(store, bus, no_icons, app):
    from PySide6.QtTest import QTest

    tab = _tab(store)
    tab._on_game_clicked(tab._find_item_by_name("a"), 0)
    assert tab.detail_panel.graphicsEffect() is not None  # fundido en curso

    QTest.qWait(qt_interface.FADE_MS + 150)
    assert tab.detail_panel.graphicsEffect() is None

    tab._on_game_clicked(tab._find_item_by_name("a"), 0)  # mismo juego: sin animación
    assert tab.detail_panel.graphicsEffect() is None


# ---------------- tareas en segundo plano (escaneo e íconos) ----------------
def _wait(condition, timeout: float = 5.0) -> None:
    """Procesa eventos hasta que se cumpla `condition` (las tareas corren en otro hilo)."""
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "la tarea en segundo plano no terminó"
        QApplication.processEvents()
        time.sleep(0.005)


def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    os.chmod(path, 0o755)
    return path


def test_background_task_delivers_result_and_progress_in_the_ui_thread(app):
    seen, results = [], []

    def job(report, cancelled):
        report(threading.get_ident())
        return threading.get_ident()

    task = qt_interface.BackgroundTask(job)
    task.progress.connect(lambda tid: seen.append((tid, threading.get_ident())))
    task.done.connect(lambda tid: results.append((tid, threading.get_ident())))
    task.start()
    _wait(lambda: results)

    worker_tid, ui_tid = results[0]
    assert worker_tid != ui_tid == threading.get_ident()  # corrió en otro hilo
    assert seen == [(worker_tid, ui_tid)]  # y avisó en el de la UI


def test_background_task_reports_failure(app, caplog):
    failed = []

    def job(report, cancelled):
        raise OSError("disco desconectado")

    task = qt_interface.BackgroundTask(job)
    task.failed.connect(lambda: failed.append(True))
    task.start()
    _wait(lambda: failed)
    assert "disco desconectado" in caplog.text


def test_background_task_cancel(app):
    started, finished = threading.Event(), []

    def job(report, cancelled):
        started.set()
        while not cancelled():
            time.sleep(0.001)
        return "cortado"

    task = qt_interface.BackgroundTask(job)
    task.done.connect(finished.append)
    task.start()
    assert started.wait(2)
    task.cancel()
    _wait(lambda: finished)
    assert finished == ["cortado"]


def test_icons_load_in_the_background(store, bus, no_icons):
    store.add_platform("steam")
    store.add_game("steam", "a", "/sin_icono/a")
    tab = qt_interface.PlatformTab("steam")
    tab.show()  # solo la pestaña a la vista saca íconos
    data = qt_interface.DataManager().collect_platform_data("steam", with_icons=False)

    tab.fill_games(data["grouped"])
    item = tab._find_item_by_name("a")
    tab.games_tree.setCurrentItem(item)
    tab._on_game_clicked(item, 0)  # se abre el detalle antes de que llegue el ícono

    _wait(lambda: not item.icon(0).isNull())
    assert "/sin_icono/a" in qt_interface._ICONS
    assert not tab.detail_panel._icon.isNull()  # el detalle abierto también lo recibe


@pytest.fixture
def icon_calls(monkeypatch):
    """Anota con qué se pidió cada ícono (ruta, appid)."""
    calls = []

    def game_icon(self, path, steam_appid=None):
        calls.append((path, steam_appid))
        return os.path.join(qt_interface.ICONS, "no_icon.ico")

    monkeypatch.setattr(qt_interface.DataManager, "game_icon", game_icon)
    return calls


def _steam_tab(store):
    store.add_platform("steam")
    store.add_game("steam", "Valheim", "/g/valheim.exe")
    tab = qt_interface.PlatformTab("steam")
    tab.show()
    return tab


def test_icons_of_steam_games_are_asked_with_the_appid(store, bus, icon_calls):
    """Con el appid, `game_icon` usa el ícono de Steam en vez del exe."""
    tab = _steam_tab(store)
    store.set_steam_appid("steam", "Valheim", "892970")
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data("steam", with_icons=False)[
            "grouped"
        ]
    )
    _wait(lambda: icon_calls)
    assert icon_calls == [("/g/valheim.exe", "892970")]


def test_setting_the_steam_id_reloads_the_icon(store, bus, icon_calls):
    tab = _steam_tab(store)
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data("steam", with_icons=False)[
            "grouped"
        ]
    )
    _wait(lambda: icon_calls)

    tab._set_steam_id("Valheim", "892970")

    _wait(lambda: len(icon_calls) == 2)
    assert icon_calls[1] == ("/g/valheim.exe", "892970")


def test_icons_stop_loading_when_cancelled(store, bus, no_icons, monkeypatch):
    """Al reconstruir o borrar la pestaña, el hilo de íconos deja de trabajar."""
    calls = []

    def slow_icon(self, path, steam_appid=None):
        calls.append(path)
        time.sleep(0.01)
        return os.path.join(qt_interface.ICONS, "no_icon.ico")

    monkeypatch.setattr(qt_interface.DataManager, "game_icon", slow_icon)
    store.add_platform("steam")
    for i in range(100):
        store.add_game("steam", f"g{i}", f"/lento/g{i}")
    tab = qt_interface.PlatformTab("steam")
    tab.show()
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data("steam", with_icons=False)[
            "grouped"
        ]
    )
    finished = []
    tab._icons_task.done.connect(finished.append)
    _wait(lambda: calls)
    tab._icons_task.cancel()
    _wait(lambda: finished)
    assert len(calls) < 100


def test_only_the_visible_tab_loads_icons(store, bus, no_icons):
    """Con muchas plataformas, las pestañas que no se ven no corren wrestool."""
    store.add_platform("steam")
    store.add_game("steam", "a", "/oculta/a")
    tab = qt_interface.PlatformTab("steam")
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data("steam", with_icons=False)[
            "grouped"
        ]
    )
    assert tab._icons_task is None

    tab.show()
    item = tab._find_item_by_name("a")
    _wait(lambda: not item.icon(0).isNull())

    tab.hide()
    assert tab._icons_task is None


def test_favorite_icon_arrives_with_the_tab_icons(store, bus, no_icons):
    """El panel de favoritos no saca íconos en el hilo de la ventana: espera a la pestaña."""
    store.add_platform("steam")
    store.add_game("steam", "a", "/favorito/a")
    store.set_favorite("steam", "a", True)
    tab = qt_interface.PlatformTab("steam")
    label = tab.favorites_panel._icon_labels["/favorito/a"]
    assert label.pixmap().isNull()

    tab.show()
    tab.fill_games(
        qt_interface.DataManager().collect_platform_data("steam", with_icons=False)[
            "grouped"
        ]
    )
    _wait(lambda: not label.pixmap().isNull())


def test_switching_to_a_tab_scatters_its_dots(store, bus, no_icons):
    tab = _tab(store)
    tab.show()
    tab.hide()
    tab.dots._vel = [[0.0, 0.0] for _ in tab.dots._vel]
    tab.show()  # como al volver a la pestaña
    assert any(v != [0.0, 0.0] for v in tab.dots._vel)


def test_sudo_in_the_search_box_answers_once_in_the_console(
    store, bus, no_icons, monkeypatch
):
    monkeypatch.setattr(qt_interface.easter_eggs.getpass, "getuser", lambda: "vos")
    store.add_platform("steam")
    win = qt_interface.MainWindow()
    win._on_reload_finished(
        [qt_interface.DataManager().collect_platform_data("steam", with_icons=False)]
    )
    tab = win.tab_widget.widget(0)
    said = []
    tab.console.connect(said.append)

    for text in ("s", "su", "sud", "sudo", "sudo ", "sudo r"):
        tab.search_bar.setText(text)

    assert len(said) == 1
    assert win.scan_status.label.text().startswith(
        "✗ vos no está en el archivo sudoers"
    )


def test_too_many_clicks_make_the_visible_dots_angry(store, bus, no_icons):
    """Se enoja la nube de fondo que se ve (no aparece otra encima)."""
    win = qt_interface.MainWindow()
    win.show()
    win.click_rage.angry.emit()
    assert win.empty_dots.angry  # sin plataformas: el logo de la pantalla inicial
    assert win.scan_status.label.text().removeprefix("✗ ") in (
        qt_interface.easter_eggs.RAGE_MESSAGES
    )

    win.empty_dots._rage_t0 -= 10_000  # como si hubieran pasado 10 segundos
    win.empty_dots._tick()
    assert not win.empty_dots.angry
    assert win.scan_status.label.text() == qt_interface.easter_eggs.CALM_MESSAGE


def test_angry_dots_are_the_ones_of_the_current_tab(store, bus, no_icons):
    store.add_platform("steam")
    win = qt_interface.MainWindow()
    win._on_reload_finished(
        [qt_interface.DataManager().collect_platform_data("steam", with_icons=False)]
    )
    win.show()
    win.click_rage.angry.emit()
    assert win.tab_widget.currentWidget().dots.angry
    assert not win.empty_dots.angry


def test_scan_status_counts_folders(app):
    status = qt_interface.ScanStatus()
    status.start("dummy")
    for i in range(1234):
        status.progress(f"/dummy/{i}")
    _wait(lambda: status.count_label.text())
    assert status.count_label.text() == "1.234 carpetas"
    status.finish("✓ listo")
    assert status.count_label.isHidden()


def test_add_platform_scans_in_the_background(
    store, bus, no_icons, tmp_path, monkeypatch
):
    _exe(tmp_path / "juegos" / "Hollow" / "Hollow.exe")
    monkeypatch.setattr(
        qt_interface,
        "ask_platform_folder",
        lambda _win: ("nueva", str(tmp_path / "juegos")),
    )
    win = qt_interface.MainWindow()

    win.add_platform()
    assert win._scanning and not win.btn_add_platform.isEnabled()
    assert win.scan_status.label.text().startswith("$ scan")
    win.add_platform()  # mientras escanea no arranca otro

    _wait(lambda: not win._scanning)
    assert win.tab_widget.tabText(win.tab_widget.currentIndex()) == "nueva"
    assert win.btn_add_platform.isEnabled()
    assert win.scan_status.label.text() == "✓ 1 juego  ·  nueva"
    assert [g.name for g in store.list_games("nueva")] == ["Hollow"]


def test_reload_tab_reports_new_games(store, bus, no_icons, tmp_path):
    folder = tmp_path / "juegos"
    _exe(folder / "a.exe")
    win = qt_interface.MainWindow()
    win.file_manager.add_platform("steam", str(folder))
    win._on_reload_finished(
        [qt_interface.DataManager().collect_platform_data("steam", with_icons=False)]
    )
    _exe(folder / "b.exe")
    _exe(folder / "c.exe")

    win._reload_tab(0)
    _wait(lambda: not win._scanning)

    assert win.scan_status.label.text() == "✓ 2 juegos nuevos"
    assert sorted(_names(win.tab_widget.widget(0))) == ["a", "b", "c"]


def test_properties_dialog_scans_new_folder_without_closing(
    store, bus, no_icons, tmp_path, monkeypatch
):
    _exe(tmp_path / "otra" / "x.exe")
    store.add_platform("steam")
    dlg = qt_interface.PlatformPropertiesDialog(None, "steam")
    monkeypatch.setattr(
        qt_interface.QFileDialog,
        "getExistingDirectory",
        lambda *a, **k: str(tmp_path / "otra"),
    )

    dlg.show()
    dlg._add_folder()
    dlg.done(0)  # Esc, la X o un click afuera mientras escanea: no cierra
    dlg.close()
    assert dlg.isVisible()

    _wait(lambda: not dlg._scanning)
    dlg.close()
    assert not dlg.isVisible()
    assert dlg.changed
    assert dlg.scan_status.label.text() == "✓ 1 juego nuevo"
    assert store.list_folders("steam") == [str(tmp_path / "otra")]


def _scan_until_cancelled(*_args, on_progress, cancelled):
    """FileManager falso: avisa una carpeta y espera a que lo cancelen (máx. 5 s)."""
    on_progress("/home/vos/steamapps/common/Valheim")
    end = time.monotonic() + 5
    while not cancelled() and time.monotonic() < end:
        time.sleep(0.005)


def test_scan_status_shows_only_the_last_folder_reported(app):
    status = qt_interface.ScanStatus()
    status.start("steam")
    for name in ("A", "B", "Valheim"):
        status.progress(f"/home/vos/steamapps/common/{name}")
    _wait(lambda: "Valheim" in status.label.text())
    assert status.label.text() == "$ scan …/common/Valheim"


def test_cancel_add_platform_shows_progress_and_adds_no_tab(
    store, bus, no_icons, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        qt_interface, "ask_platform_folder", lambda _win: ("nueva", str(tmp_path))
    )
    win = qt_interface.MainWindow()
    monkeypatch.setattr(win.file_manager, "add_platform", _scan_until_cancelled)
    tabs_before = win.tab_widget.count()

    win.add_platform()
    assert win.scan_status.cancel_btn.isVisibleTo(win.scan_status)
    _wait(lambda: "Valheim" in win.scan_status.label.text())
    win.scan_status.cancel_btn.click()
    _wait(lambda: not win._scanning)

    assert win.scan_status.label.text() == qt_interface.SCAN_CANCELLED
    assert not win.scan_status.cancel_btn.isVisibleTo(win.scan_status)
    assert win.tab_widget.count() == tabs_before
    assert win.btn_add_platform.isEnabled()
    assert win.empty_label.text() == qt_interface.EMPTY_HINT


def test_ctrl_c_cancels_the_scan_like_a_terminal(
    store, bus, no_icons, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        qt_interface, "ask_platform_folder", lambda _win: ("nueva", str(tmp_path))
    )
    win = qt_interface.MainWindow()
    monkeypatch.setattr(win.file_manager, "add_platform", _scan_until_cancelled)
    win.show()
    win.activateWindow()
    assert QTest.qWaitForWindowActive(
        win, 2000
    )  # los atajos solo van a la ventana activa
    assert not win.scan_status.cancel_shortcut.isEnabled()  # sin escaneo, Ctrl+C libre

    win.add_platform()
    QTest.keyClick(win, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    _wait(lambda: not win._scanning)

    assert win.scan_status.label.text() == qt_interface.SCAN_CANCELLED
    assert not win.scan_status.cancel_shortcut.isEnabled()


def test_cancel_add_folder_in_properties_does_not_mark_changes(
    store, bus, no_icons, tmp_path, monkeypatch
):
    store.add_platform("steam")
    dlg = qt_interface.PlatformPropertiesDialog(None, "steam")
    monkeypatch.setattr(dlg.file_manager, "add_folder", _scan_until_cancelled)
    monkeypatch.setattr(
        qt_interface.QFileDialog,
        "getExistingDirectory",
        lambda *a, **k: str(tmp_path),
    )

    dlg._add_folder()
    dlg.scan_status.cancel_btn.click()
    _wait(lambda: not dlg._scanning)

    assert dlg.scan_status.label.text() == qt_interface.SCAN_CANCELLED
    assert not dlg.changed
    assert all(btn.isEnabled() for btn in dlg._buttons)


def test_detail_panel_shows_steam_id(store, bus, no_icons):
    tab = _tab(store)
    tab.detail_panel.show_game("a")
    assert tab.detail_panel.steam_tag.isHidden()

    tab._set_steam_id("a", "892970")
    assert not tab.detail_panel.steam_tag.isHidden()
    assert tab.detail_panel.steam_tag.text() == "Steam  ·  892970"

    tab.detail_panel.show_game("b")
    assert tab.detail_panel.steam_tag.isHidden()


def _session(kind, seconds):
    from data_access.store import Session

    started = "1970-01-01T00:00:00" if kind == "legacy" else "2026-12-01T10:00:00"
    return Session("id", "steam", "a", "pc", kind, started, seconds, 1, None, None, [])


def _bars(panel):
    """(bloques llenos, bloques vacíos) de cada fila, None si no tiene barra."""
    rows = panel.findChildren(qt_interface.QWidget, "sessionRow")
    out = []
    for row in rows:
        full = row.findChildren(qt_interface.QLabel, "sessionBar")
        off = row.findChildren(qt_interface.QLabel, "sessionBarOff")
        out.append((len(full[0].text()), len(off[0].text())) if full else None)
    return out


def test_session_bars_ignore_legacy_and_never_look_empty(store, bus, no_icons):
    panel = _tab(store).detail_panel
    panel._populate_sessions(
        [
            _session("session", 3600),
            _session("session", 60),  # 1/60 de la más larga: redondearía a 0
            _session("session", 0),
            _session("legacy", 1_000_000),  # no debe achicar a las reales
        ]
    )
    assert _bars(panel) == [(16, 0), (1, 15), (0, 16), None]


def test_launch_failure_is_said_in_the_console_of_its_tab(store, bus, no_icons):
    tab = _tab(store)
    said = []
    tab.console.connect(said.append)
    bus.notify_game_failed("otra", "a", "no")  # otra plataforma: no es de esta pestaña
    bus.notify_game_failed("steam", "a", "Wine no está disponible")
    assert said == ["✗ a: Wine no está disponible"]


@pytest.fixture
def compiling(bus, no_icons, monkeypatch):
    """Ventana con el juego `a` compilando; los mensajes comunes duran 20 ms."""
    monkeypatch.setattr(qt_interface, "STATUS_HIDE_MS", 20)
    win = qt_interface.MainWindow()
    bus.notify_game_compiling("steam", "a")
    return win, win.scan_status


COMPILING_A = "⚙ a: compilando sombreadores…"


def test_compiling_notice_stays_until_the_game_opens(store, bus, compiling):
    win, status = compiling
    QTest.qWait(60)  # un mensaje común ya se habría ido
    assert status.isVisibleTo(win) and status.label.text() == COMPILING_A
    assert not status.cancel_btn.isVisibleTo(status)  # no es un escaneo
    bus.notify_game_started("steam", "a")
    assert not status.isVisibleTo(win)


def test_compiling_notice_comes_back_after_another_message(store, bus, compiling):
    win, status = compiling
    win._say("hola")
    assert status.label.text() == "hola"
    _wait(lambda: status.label.text() == COMPILING_A)
    assert status.isVisibleTo(win)


def test_compiling_notice_goes_away_if_the_launch_fails(store, bus, compiling):
    win, status = compiling
    bus.notify_game_failed("steam", "a", "Steam no lanzo el juego")
    assert not status.isVisibleTo(win)


def test_compiling_notice_lists_every_game(store, bus, compiling):
    _win, status = compiling
    bus.notify_game_compiling("steam", "b")
    assert status.label.text() == "⚙ a, b: compilando sombreadores…"
    bus.notify_game_started("steam", "b")
    assert status.label.text() == COMPILING_A


def test_compiling_notice_does_not_cover_a_running_scan(
    store, bus, no_icons, tmp_path, monkeypatch
):
    monkeypatch.setattr(qt_interface, "STATUS_HIDE_MS", 20)
    monkeypatch.setattr(
        qt_interface, "ask_platform_folder", lambda _win: ("nueva", str(tmp_path))
    )
    win = qt_interface.MainWindow()
    monkeypatch.setattr(win.file_manager, "add_platform", _scan_until_cancelled)
    status = win.scan_status
    win.add_platform()
    _wait(lambda: "Valheim" in status.label.text())

    bus.notify_game_compiling("steam", "a")
    assert "Valheim" in status.label.text()  # la línea del escaneo sigue
    assert status.cancel_btn.isVisibleTo(status)

    status.cancel_btn.click()
    _wait(lambda: not win._scanning)
    _wait(lambda: status.label.text() == COMPILING_A)  # el aviso aparece al terminar
    assert not status.cancel_btn.isVisibleTo(status)


def test_launch_failure_in_an_open_tab_is_shown_and_clears_the_notice(
    store, bus, no_icons, monkeypatch
):
    monkeypatch.setattr(qt_interface, "STATUS_HIDE_MS", 20)
    store.add_platform("steam")
    store.add_game("steam", "a", "/a")
    win = qt_interface.MainWindow()
    _wait(lambda: win.tab_widget.count() == 1)  # las pestañas cargan en segundo plano
    status = win.scan_status
    bus.notify_game_compiling("steam", "a")
    assert status.label.text() == COMPILING_A

    bus.notify_game_failed("steam", "a", "Wine no está disponible")
    assert status.label.text() == "✗ a: Wine no está disponible"

    QTest.qWait(80)  # el motivo se va y el aviso de compilación no vuelve
    assert not status.isVisibleTo(win)


def test_compiling_notice_follows_signals_from_another_thread(
    store, bus, no_icons, monkeypatch
):
    win = qt_interface.MainWindow()
    status = win.scan_status

    def run(emit):
        thread = threading.Thread(target=emit, args=("steam", "a"))
        thread.start()
        thread.join()

    run(bus.notify_game_compiling)
    _wait(lambda: status.label.text() == COMPILING_A)
    run(bus.notify_game_started)
    _wait(lambda: not status.isVisibleTo(win))
