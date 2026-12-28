import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_app_icon_is_borderless_cobalt_mi_logo(qapp: QApplication) -> None:
    """The product icon must be the unified Cobalt Blue MI squircle with no black border."""
    from PySide6.QtGui import QImageReader

    from ui.icons import APP_ICON_ICO, APP_ICON_SVG, app_icon

    linux_svg = (
        Path(__file__).resolve().parent.parent
        / "packaging"
        / "linux"
        / "xiaomi-recovery-to-fastboot.svg"
    )
    assert APP_ICON_SVG.exists(), "app_icon.svg (vector source) is missing"
    assert APP_ICON_ICO.exists(), "app_icon.ico (Windows shell icon) is missing"
    assert linux_svg.exists(), "Linux desktop SVG icon is missing"
    assert APP_ICON_SVG.read_text(encoding="utf-8") == linux_svg.read_text(encoding="utf-8")

    icon = app_icon()
    assert not icon.isNull()
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    for expected in ((16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)):
        assert expected in sizes

    image = icon.pixmap(32, 32).toImage()
    # Corners must be fully transparent: no black outer plate or border.
    for x, y in ((0, 0), (31, 0), (0, 31), (31, 31)):
        assert image.pixelColor(x, y).alpha() == 0

    # Inner tile surface (above MI glyph) must be Royal Cobalt Blue, not dark black or orange.
    tile_px = image.pixelColor(16, 5)
    assert tile_px.alpha() == 255
    assert tile_px.blue() > 150 and tile_px.blue() > tile_px.red() * 2

    # White MI glyph stroke (left stem of M at x=33/128*32 ≈ 8, y=64/128*32 = 16).
    glyph_px = image.pixelColor(8, 16)
    assert glyph_px.alpha() == 255
    assert glyph_px.red() > 220 and glyph_px.green() > 220 and glyph_px.blue() > 220

    reader = QImageReader(str(APP_ICON_ICO))
    assert reader.imageCount() == 7, "ICO must embed all 7 shell sizes (16..256 px)"
