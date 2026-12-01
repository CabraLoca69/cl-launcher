import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF
from PySide6.QtGui import QColor, QEnterEvent
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from interface_files import brand


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def palette():
    """Restaura la paleta global tras cada test."""
    saved = dict(brand._palette)
    yield
    brand._palette.clear()
    brand._palette.update(saved)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "menos de 1 min"),
        (59.9, "menos de 1 min"),
        (60, "1 min"),
        (45 * 60, "45 min"),
        (3599, "59 min"),
        (3600, "1 h 00 min"),
        (3600 + 5 * 60, "1 h 05 min"),
        (2 * 3600 + 59 * 60, "2 h 59 min"),
    ],
)
def test_duration_text(seconds, expected):
    assert brand.duration_text(seconds) == expected


@pytest.mark.parametrize(
    ("fraction", "filled"),
    [(0, 0), (0.5, 6), (1, 12), (-3, 0), (7, 12), (0.04, 0)],
)
def test_progress_bar_fixed_width_and_clamp(fraction, filled):
    full, empty = brand.progress_bar(fraction)
    assert (len(full), len(empty)) == (filled, 12 - filled)
    assert set(full) <= {"█"} and set(empty) <= {"░"}


def test_progress_bar_custom_width():
    full, empty = brand.progress_bar(0.25, width=8)
    assert len(full) + len(empty) == 8 and len(full) == 2


def test_load_fonts_empty_dir(app, tmp_path):
    assert brand.load_fonts(tmp_path) == []


def test_load_fonts_ignores_invalid_file(app, tmp_path):
    (tmp_path / "roto.ttf").write_bytes(b"no es una fuente")
    assert brand.load_fonts(tmp_path) == []


def test_load_fonts_real_dir(app):
    families = brand.load_fonts()
    if not any(brand.FONTS_DIR.glob("*.[ot]tf")):
        pytest.skip("no hay fuentes en data/themes/fonts")
    assert families == sorted(families)
    assert "JetBrains Mono" in families


def test_set_palette_and_color(palette):
    brand.set_palette({"accent": "#112233"})
    c = brand.color("accent", 100)
    assert (c.red(), c.green(), c.blue(), c.alpha()) == (0x11, 0x22, 0x33, 100)
    assert brand.color("accent").alpha() == 255
    # las claves no pasadas se conservan
    assert brand.color("bg") == QColor(brand._palette["bg"])


def test_color_unknown_name(palette):
    with pytest.raises(KeyError):
        brand.color("no_existe")


def test_active_timer_hidden_widget_does_not_run(app):
    ticks = []
    w = QWidget()
    timer = brand.ActiveTimer(w, lambda: ticks.append(1))
    assert not timer.running
    timer._sync()
    assert not timer.running


def test_active_timer_stops_on_hide(app):
    w = QWidget()
    timer = brand.ActiveTimer(w, lambda: None)
    w.show()
    app.processEvents()
    w.hide()
    app.processEvents()
    assert not timer.running
    w.close()


@pytest.mark.parametrize("n", [1, 10, 520])
def test_sphere_points_count_and_unit_radius(n):
    points = brand.sphere_points(n)
    assert len(points) == n
    for x, y, z in points:
        assert x * x + y * y + z * z == pytest.approx(1.0)


def test_text_points_count(app):
    built = brand.text_points("cl/", 200, gray_from=2)
    if built is None:
        pytest.skip("sin fuente que dibuje texto")
    points, colors = built
    assert len(points) == len(colors) == 200
    assert set(colors) <= {0, 1, 2}


def test_dotfield_step_fills_buckets(app):
    f = brand.DotField(count=100)
    f.resize(400, 300)
    f.step()
    assert f._buckets
    assert sum(len(v) for v in f._buckets.values()) <= 100


def test_dotfield_tiny_size_does_not_break(app):
    f = brand.DotField(count=50)
    f.resize(5, 5)
    f.step()
    assert f._buckets == {}


def test_dotfield_burst(app):
    f = brand.DotField(count=50)
    assert all(v == [0.0, 0.0] for v in f._vel)
    f.burst()
    assert f._party == 1.0
    assert any(v != [0.0, 0.0] for v in f._vel)


def test_dotfield_scatter_disperses_without_party_colors(app):
    """Al cambiar de pestaña los puntos se desarman, pero no es un festejo."""
    f = brand.DotField(count=100)
    f.resize(400, 300)
    f.scatter()
    f.step()
    assert f._party == 0.0
    assert any(v != [0.0, 0.0] for v in f._vel)
    assert {ci for ci, _depth in f._buckets} <= {0, 1, 2}
    for _ in range(300):  # el resorte los trae de vuelta
        f.step()
    assert all(abs(o[0]) + abs(o[1]) < 1 for o in f._off)


def test_dotfield_rage_turns_the_same_dots_red_and_calms_down(app):
    f = brand.DotField(count=120)
    f.resize(400, 300)
    calmed = []
    f.calmed.connect(lambda: calmed.append(1))

    assert f.rage()
    assert not f.rage()  # ya estaban enojados
    for _ in range(20):  # ~0,6 s: ya del todo enojados
        f._tick()
    assert f._rage == 1.0
    assert brand.ANGRY in {ci for ci, _depth in f._buckets}
    assert sum(len(v) for v in f._buckets.values()) <= 120  # los mismos puntos

    total_ms = brand.RAGE_IN_MS + brand.RAGE_HOLD_MS + brand.RAGE_OUT_MS
    for _ in range(total_ms // brand.FRAME_MS + 2):
        f._tick()
    assert calmed == [1]
    assert not f.angry and f._rage == 0.0
    f.step()
    assert brand.ANGRY not in {ci for ci, _depth in f._buckets}


def test_dotfield_burst_colors_buckets(app):
    f = brand.DotField(count=100)
    f.resize(400, 300)
    f.burst()
    f.step()
    assert {ci for ci, _depth in f._buckets} <= {3, 4, 5}


def test_dotfield_logo_shape(app):
    f = brand.DotField(shape="logo", count=100)
    f.resize(400, 300)
    f.step()
    assert len(f._target) == len(f._colors) == 100


def test_dotfield_logo_falls_back_to_sphere(app, monkeypatch):
    monkeypatch.setattr(brand, "text_points", lambda *a, **k: None)
    f = brand.DotField(shape="logo", count=60)
    assert f._target == brand.sphere_points(60)
    f.resize(400, 300)
    f.step()


def test_glow_button_starts_without_shadow(app):
    b = brand.GlowButton("Jugar")
    assert not b._shadow.isEnabled()


def test_glow_button_apply(app):
    b = brand.GlowButton("Jugar")
    b._apply(1.0)
    assert b._shadow.isEnabled()
    assert b._shadow.blurRadius() == brand.GlowButton.GLOW_BLUR
    assert b._shadow.color().alpha() == brand.GlowButton.GLOW_ALPHA
    b._apply(0)
    assert not b._shadow.isEnabled()
    assert b._shadow.blurRadius() == 0


def test_glow_button_enter_leave_animates(app):
    b = brand.GlowButton("Jugar")
    p = QPointF(1, 1)
    b.enterEvent(QEnterEvent(p, p, p))
    assert b._anim.endValue() == 1.0
    b._anim.setCurrentTime(b._anim.duration())
    assert b._glow == pytest.approx(1.0)
    assert b._shadow.isEnabled()

    b.leaveEvent(QEvent(QEvent.Type.Leave))
    assert b._anim.endValue() == 0.0
    b._anim.setCurrentTime(b._anim.duration())
    assert b._glow == pytest.approx(0.0)
    assert not b._shadow.isEnabled()


def test_glow_button_disabled_does_not_glow_on_enter(app):
    b = brand.GlowButton("Jugar")
    b.setEnabled(False)
    p = QPointF(1, 1)
    b.enterEvent(QEnterEvent(p, p, p))
    assert b._glow == 0.0
    assert b._anim.state() != b._anim.State.Running


def test_eyebrow_object_names(app):
    box = brand.eyebrow("01", "favoritos")
    num = box.findChild(QLabel, "eyebrowNum")
    label = box.findChild(QLabel, "eyebrow")
    assert num.text() == "01"
    assert label.text() == "  ·  favoritos"
    assert box.text_label is label


def test_logo_object_names(app):
    box = brand.logo("mi app")
    assert box.objectName() == "brandLogo"
    texts = {
        name: box.findChild(QLabel, name).text()
        for name in ("brandMark", "brandSlash", "brandName")
    }
    assert texts == {"brandMark": "cl", "brandSlash": "/", "brandName": " mi app"}


def test_logo_default_name(app):
    assert brand.logo().findChild(QLabel, "brandName").text() == " launcher"


@pytest.mark.parametrize("s", [0, 50, 137.5, 300, 1000])
def test_rounded_rect_point_stays_on_border(s):
    rect = brand.QRectF(10, 20, 200, 100)
    x, y = brand.rounded_rect_point(rect, 20, s)
    assert rect.adjusted(-0.01, -0.01, 0.01, 0.01).contains(brand.QPointF(x, y))
    inner = rect.adjusted(1, 1, -1, -1)
    assert not inner.contains(brand.QPointF(x, y))


def test_rounded_rect_point_wraps_around():
    rect = brand.QRectF(0, 0, 100, 40)
    perimeter = 2 * (60 + 0) + 4 * (3.14159265 * 20 / 2)  # radio = mitad del alto
    a = brand.rounded_rect_point(rect, 30, 12)
    b = brand.rounded_rect_point(rect, 30, 12 + perimeter)
    assert a == pytest.approx(b, abs=1e-3)


def test_dotfield_orbit_goes_around_rect(app, monkeypatch):
    far = type("FarCursor", (), {"pos": staticmethod(lambda: QPoint(-9999, -9999))})
    monkeypatch.setattr(brand, "QCursor", far)  # que el mouse no empuje los puntos
    f = brand.DotField(shape="orbit", count=80)
    f.resize(400, 300)
    card = brand.QRectF(40, 40, 320, 120)
    f.orbit_rect = lambda: card
    for _ in range(200):
        f.step()
    points = [p for pts in f._buckets.values() for p in pts]
    assert points
    for p in points:
        assert not card.adjusted(2, 2, -2, -2).contains(p)
        assert card.adjusted(-30, -30, 30, 30).contains(p)


def test_dotfield_orbit_without_rect_uses_sphere(app):
    f = brand.DotField(shape="orbit", count=60)
    assert f._target == brand.sphere_points(60)
    f.resize(400, 300)
    f.step()
    assert f._buckets
