import sys
from pathlib import Path

import pytest
from PIL import Image

from data_access.datafiles import ICONS_CACHE_DIR
from helpers.icon_utils import icon_cache_name
from platform_adapters import icons_handler

windows = pytest.mark.skipif(sys.platform != "win32", reason="íconos de .exe con win32")

# Siempre está y tiene ícono propio
EXPLORER = r"C:\Windows\explorer.exe"


@pytest.fixture
def provider():
    for f in ICONS_CACHE_DIR.glob(f"{icon_cache_name(EXPLORER)}.*"):
        f.unlink()
    return icons_handler.WindowsIconProvider()


@windows
def test_extracts_and_caches_the_exe_icon(provider):
    icon = Path(provider.get_icon(EXPLORER, size=(32, 32)))
    assert icon.parent == ICONS_CACHE_DIR
    assert icon.is_file()
    assert Image.open(icon).getextrema()[3][1] > 0  # tiene algo visible


@windows
def test_second_call_uses_the_cache(provider, monkeypatch):
    first = provider.get_icon(EXPLORER, size=(32, 32))

    def boom(*_):
        raise AssertionError("no debería volver a extraer")

    monkeypatch.setattr(icons_handler.win32gui, "ExtractIconEx", boom)
    assert provider.get_icon(EXPLORER, size=(32, 32)) == first


@windows
def test_missing_exe_falls_back_to_default_icon(provider, tmp_path):
    icon = Path(provider.get_icon(str(tmp_path / "no_existe.exe")))
    assert icon.is_file()
    assert icon.stem == "no_icon"


@windows
@pytest.mark.xfail(
    strict=True,
    reason="la UI pide el default (16x16) y ExtractIconEx no da más de 32x32",
)
def test_icon_the_ui_gets_is_big_enough(provider):
    """La UI llama `get_icon(path)` sin tamaño y lo muestra escalado a 128."""
    icon = provider.get_icon(EXPLORER)
    assert min(Image.open(icon).size) >= 128
