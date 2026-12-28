"""Gói stylesheet QSS cho giao diện Cobalt Bento (Sáng / Tối) sinh hoàn toàn từ token chủ đề."""

from __future__ import annotations

from core.models import get_resource_path
from ui.styles.controls import build_controls_qss
from ui.styles.data_views import build_data_views_qss
from ui.styles.shell import build_shell_qss
from ui.theme import TOKENS as T


def build_stylesheet() -> str:
    """Ghép toàn bộ QSS ứng dụng (khung giao diện, điều khiển, bảng dữ liệu) theo chế độ Sáng/Tối hiện tại."""
    check_svg = get_resource_path("ui", "assets", "check.svg").as_posix()
    minus_svg = get_resource_path("ui", "assets", "minus.svg").as_posix()
    chevron_down_file = "chevron_down_dark.svg" if T.is_dark else "chevron_down_light.svg"
    chevron_up_file = "chevron_up_dark.svg" if T.is_dark else "chevron_up_light.svg"
    chevron_svg = get_resource_path("ui", "assets", chevron_down_file).as_posix()
    chevron_up_svg = get_resource_path("ui", "assets", chevron_up_file).as_posix()
    return "\n".join(
        (
            build_shell_qss(),
            build_controls_qss(check_svg, minus_svg, chevron_svg, chevron_up_svg),
            build_data_views_qss(check_svg),
        )
    )


__all__ = ["build_stylesheet", "build_shell_qss", "build_controls_qss", "build_data_views_qss"]
