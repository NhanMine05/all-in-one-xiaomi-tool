

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_app_icon_is_borderless_transparent_bolt(qapp: QApplication) -> None:
    """The product icon must have no dark plate/border and stay crisp at shell sizes."""
    from PySide6.QtGui import QImageReader

    from ui.icons import APP_ICON_ICO, APP_ICON_SVG, app_icon

    assert APP_ICON_SVG.exists(), "app_icon.svg (vector source) is missing"
    assert APP_ICON_ICO.exists(), "app_icon.ico (Windows shell icon) is missing"

    icon = app_icon()
    assert not icon.isNull()
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    for expected in ((16, 16), (24, 24), (32, 32), (48, 48), (256, 256)):
        assert expected in sizes

    image = icon.pixmap(32, 32).toImage()
    # Corners must be fully transparent: no black square plate or border.
    for x, y in ((0, 0), (31, 0), (0, 31), (31, 31)):
        assert image.pixelColor(x, y).alpha() == 0
    # Centre is the solid orange bolt (#FF7A26), not a near-black plate.
    centre = image.pixelColor(16, 16)
    assert centre.alpha() == 255
    assert centre.red() > 200 and 90 <= centre.green() <= 150 and centre.blue() < 80

    reader = QImageReader(str(APP_ICON_ICO))
    assert reader.imageCount() >= 5, "ICO must embed multiple sizes, not one upscaled bitmap"
