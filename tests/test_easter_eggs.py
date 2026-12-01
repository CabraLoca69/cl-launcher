import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from interface_files import easter_eggs


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# ---------------- buscador ----------------
@pytest.mark.parametrize("text", ["sudo", "SUDO rm", "  sudo   apt install horas"])
def test_sudo_is_not_in_the_sudoers_file(text, monkeypatch):
    monkeypatch.setattr(easter_eggs.getpass, "getuser", lambda: "vos")
    joke = easter_eggs.search_joke(text)
    assert joke is not None
    assert joke.startswith("✗ vos no está en el archivo sudoers")


@pytest.mark.parametrize("text", ["rm -rf /", "rm  -rf ~", "RM -FR horas"])
def test_rm_rf_keeps_your_hours_safe(text):
    assert easter_eggs.search_joke(text) == (
        "✗ rm: permiso denegado. Tus horas están a salvo."
    )


@pytest.mark.parametrize("text", ["", "hollow", "pseudo", "rm", "form -rf"])
def test_normal_searches_are_not_jokes(text):
    assert easter_eggs.search_joke(text) is None


def test_sudo_without_a_user_name_still_answers(monkeypatch):
    def no_user():
        raise OSError

    monkeypatch.setattr(easter_eggs.getpass, "getuser", no_user)
    assert "usuario no está" in easter_eggs.search_joke("sudo")


# ---------------- clicks de más ----------------
def _window():
    win = QWidget()
    layout = QVBoxLayout(win)
    label, button = QLabel("vacío"), QPushButton("botón")
    layout.addWidget(label)
    layout.addWidget(button)
    win.resize(300, 200)
    return win, label, button


def test_is_interactive_looks_at_the_parents(app):
    win, label, button = _window()
    inner = QLabel(button)  # un label dentro de un botón sigue siendo el botón
    assert easter_eggs.is_interactive(button)
    assert easter_eggs.is_interactive(inner)
    assert not easter_eggs.is_interactive(label)
    assert not easter_eggs.is_interactive(win)


def test_click_rage_warns_once_then_gets_angry(app):
    win, *_ = _window()
    rage = easter_eggs.ClickRage(win)
    warned, angry = [], []
    rage.warned.connect(lambda: warned.append(1))
    rage.angry.connect(lambda: angry.append(1))

    for i in range(easter_eggs.RAGE_CLICKS - 1):
        rage.click(now=i * 0.1)
    assert len(warned) == 1 and angry == []

    rage.click(now=1.0)
    assert len(angry) == 1


def test_slow_clicks_do_not_add_up(app):
    win, *_ = _window()
    rage = easter_eggs.ClickRage(win)
    angry = []
    rage.angry.connect(lambda: angry.append(1))
    for i in range(easter_eggs.RAGE_CLICKS * 2):
        rage.click(now=i * easter_eggs.RAGE_WINDOW_S)
    assert angry == []


def test_only_clicks_on_empty_areas_count(app):
    win, label, button = _window()
    rage = easter_eggs.ClickRage(win)
    angry = []
    rage.angry.connect(lambda: angry.append(1))
    win.show()

    for _ in range(easter_eggs.RAGE_CLICKS):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert angry == []

    for _ in range(easter_eggs.RAGE_CLICKS):
        QTest.mouseClick(label, Qt.MouseButton.LeftButton)
    assert len(angry) == 1
