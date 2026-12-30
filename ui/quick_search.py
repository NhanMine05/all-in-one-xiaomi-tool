"""Bộ tìm nhanh không dấu trên thanh tiêu đề: chuẩn hóa văn bản, khớp điểm, danh sách xổ xuống và điều hướng phím."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import TYPE_CHECKING, AbstractSet, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from ui.icons import svg_pixmap
from ui.navigation_spec import (
    NAV_DEFS,
    PAGE_SEARCH_KEYWORDS,
    PAGE_TITLES,
    build_quick_search_subtitle,
)
from ui.theme import TOKENS as T, apply_card_shadow
from ui.widgets import set_dynamic_prop, set_themed_pixmap

if TYPE_CHECKING:
    from ui.main_window import MainWindow

_WORD_SPLIT_RE = re.compile(r"[\s._/\-·]+")


def normalize_search_text(text: str) -> str:
    """Chuyển chữ thường và bỏ toàn bộ dấu tiếng Việt / Unicode (bao gồm đ/Đ -> d)."""
    if not text:
        return ""
    folded = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


@dataclass(frozen=True)
class QuickSearchMatch:
    """Một mục trang đích khớp truy vấn hiển thị trong danh sách tìm nhanh."""

    page_index: int
    icon_name: str
    title: str
    subtitle: str
    keywords: str


def match_quick_search_pages(
    i18n: I18nManager,
    raw_query: str,
    nav_defs: Sequence[Tuple[str, str]] = NAV_DEFS,
    page_titles: Sequence[str] = PAGE_TITLES,
    page_keywords: Sequence[str] = PAGE_SEARCH_KEYWORDS,
    hidden_pages: Optional[AbstractSet[int]] = None,
) -> List[QuickSearchMatch]:
    """Chấm điểm và lọc các trang phù hợp theo tên tab, tiêu đề song ngữ VI/EN và từ khóa mở rộng."""
    translate = i18n.t
    normalized_query = normalize_search_text(raw_query)
    tokens = normalized_query.split() if normalized_query else []

    translations = getattr(i18n, "_translations", {})
    vi_map = translations.get("vi", {}) if isinstance(translations, dict) else {}
    en_map = translations.get("en", {}) if isinstance(translations, dict) else {}

    scored: List[Tuple[int, int, QuickSearchMatch]] = []
    for idx, (icon_name, nav_key) in enumerate(nav_defs):
        if hidden_pages and idx in hidden_pages:
            continue
        title = translate(nav_key)
        subtitle = build_quick_search_subtitle(i18n, idx)
        keywords = page_keywords[idx]
        match = QuickSearchMatch(
            page_index=idx,
            icon_name=icon_name,
            title=title,
            subtitle=subtitle,
            keywords=keywords,
        )

        if not tokens:
            scored.append((0, idx, match))
            continue

        page_title_key = page_titles[idx]
        nav_texts = (
            normalize_search_text(title),
            normalize_search_text(vi_map.get(nav_key, "")),
            normalize_search_text(en_map.get(nav_key, "")),
        )
        page_texts = (
            normalize_search_text(translate(page_title_key)),
            normalize_search_text(vi_map.get(page_title_key, "")),
            normalize_search_text(en_map.get(page_title_key, "")),
        )
        subtitle_norm = normalize_search_text(subtitle)
        keywords_norm = normalize_search_text(keywords)
        keyword_words = keywords_norm.split()
        keyword_subwords = [word for word in _WORD_SPLIT_RE.split(f"{keywords_norm} {subtitle_norm}") if word]

        worst_tier = 0
        all_matched = True
        for token in tokens:
            if any(
                text.startswith(token)
                or any(word.startswith(token) for word in _WORD_SPLIT_RE.split(text))
                for text in nav_texts
                if text
            ):
                token_tier = 0
            elif any(token in text for text in nav_texts if text):
                token_tier = 1
            elif any(token in text for text in page_texts if text):
                token_tier = 2
            elif any(word.startswith(token) for word in keyword_words) or any(
                word.startswith(token) for word in keyword_subwords
            ):
                token_tier = 3
            else:
                all_matched = False
                break
            worst_tier = max(worst_tier, token_tier)

        if not all_matched:
            continue

        rank = worst_tier * 10
        if any(text.startswith(normalized_query) for text in nav_texts if text):
            rank -= 5
        elif any(normalized_query in text for text in nav_texts if text):
            rank -= 2

        scored.append((rank, idx, match))

    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in scored]


class _ElidedLabel(QLabel):
    """Nhãn 1 dòng tự cắt dấu '...' khi tràn ngang để không đẩy rộng khung popup."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        super().setText(text)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(min(hint.width(), 120), hint.height())

    def full_text(self) -> str:
        return self._full_text

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._update_elided()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_elided()

    def _update_elided(self) -> None:
        available_width = self.contentsRect().width()
        if available_width <= 20:
            super().setText(self._full_text)
            return
        elided = self.fontMetrics().elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            available_width,
        )
        if self.text() != elided:
            super().setText(elided)


class _QuickSearchRow(QFrame):
    """Một dòng kết quả có thể bấm chuột hoặc di chuyển highlight bằng phím mũi tên trong QuickSearchPopup."""

    activated = Signal(int)
    hovered = Signal(int)

    ROW_HEIGHT = 52

    def __init__(
        self,
        row_index: int,
        match: QuickSearchMatch,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.row_index = row_index
        self.match = match
        self._highlighted = False

        self.setProperty("quickSearchRow", True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.ROW_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(10)

        self._icon_badge = QLabel()
        self._icon_badge.setFixedSize(32, 32)
        self._icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_badge.setProperty("quickSearchIcon", True)
        self._icon_badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(1)

        self._title_lbl = _ElidedLabel(match.title)
        self._title_lbl.setProperty("quickSearchTitle", True)
        self._title_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._sub_lbl = _ElidedLabel(match.subtitle)
        self._sub_lbl.setProperty("quickSearchSub", True)
        self._sub_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        text_column.addWidget(self._title_lbl)
        text_column.addWidget(self._sub_lbl)

        self._arrow_lbl = QLabel()
        self._arrow_lbl.setFixedSize(16, 16)
        self._arrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._arrow_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout.addWidget(self._icon_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(text_column, 1)
        layout.addWidget(self._arrow_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        self.set_highlighted(False)

    def set_highlighted(self, highlighted: bool) -> None:
        self._highlighted = bool(highlighted)
        set_dynamic_prop(self, "highlighted", self._highlighted)
        set_dynamic_prop(self._icon_badge, "highlighted", self._highlighted)
        set_dynamic_prop(self._title_lbl, "highlighted", self._highlighted)
        set_dynamic_prop(self._sub_lbl, "highlighted", self._highlighted)

        icon_color = T.accent_on if self._highlighted else T.accent_soft_fg
        self._icon_badge.setPixmap(svg_pixmap(self.match.icon_name, icon_color, size=16))
        if self._highlighted:
            self._arrow_lbl.setPixmap(svg_pixmap("arrow_right", T.accent_soft_fg, size=14))
        else:
            self._arrow_lbl.setPixmap(QPixmap())

    def apply_theme(self) -> None:
        self.set_highlighted(self._highlighted)

    def enterEvent(self, event: QEvent) -> None:
        self.hovered.emit(self.row_index)
        super().enterEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.activated.emit(self.match.page_index)
            return
        super().mousePressEvent(event)


class QuickSearchPopup(QFrame):
    """Danh sách gợi ý nổi (không chiếm focus của ô nhập) neo ngay dưới QuickSearchBox."""

    item_activated = Signal(int)

    MIN_WIDTH = 280
    PREFERRED_WIDTH = 344
    MAX_HEIGHT = 396

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("QuickSearchPopup")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumWidth(self.MIN_WIDTH)
        apply_card_shadow(self, blur=26, y_offset=8)

        self._matches: List[QuickSearchMatch] = []
        self._rows: List[_QuickSearchRow] = []
        self._highlighted_idx: int = -1

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(6, 6, 6, 6)
        outer_layout.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._list_host = QWidget()
        self._list_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list_lay = QVBoxLayout(self._list_host)
        self._list_lay.setContentsMargins(0, 0, 0, 0)
        self._list_lay.setSpacing(3)
        self._list_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._list_host)

        self._empty_row = QFrame()
        self._empty_row.setObjectName("QuickSearchEmpty")
        self._empty_row.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        empty_layout = QHBoxLayout(self._empty_row)
        empty_layout.setContentsMargins(10, 12, 10, 12)
        empty_layout.setSpacing(10)

        self._empty_icon = QLabel()
        self._empty_icon.setObjectName("QuickSearchEmptyIcon")
        self._empty_icon.setFixedSize(32, 32)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        set_themed_pixmap(self._empty_icon, "search", "text_muted", size=15)

        self._empty_lbl = QLabel()
        self._empty_lbl.setObjectName("QuickSearchEmptyText")
        self._empty_lbl.setWordWrap(True)
        self._empty_lbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        empty_layout.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        empty_layout.addWidget(self._empty_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        self._empty_row.setVisible(False)

        outer_layout.addWidget(self._scroll)
        outer_layout.addWidget(self._empty_row)
        self.hide()

    def is_open(self) -> bool:
        return not self.isHidden()

    def matches(self) -> List[QuickSearchMatch]:
        return list(self._matches)

    def rows(self) -> List[_QuickSearchRow]:
        return list(self._rows)

    def highlighted_index(self) -> int:
        return self._highlighted_idx

    def highlighted_page_index(self) -> Optional[int]:
        if 0 <= self._highlighted_idx < len(self._matches):
            return self._matches[self._highlighted_idx].page_index
        if self._matches:
            return self._matches[0].page_index
        return None

    def set_results(self, matches: List[QuickSearchMatch], empty_text: str) -> None:
        while self._list_lay.count():
            item = self._list_lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        self._rows.clear()
        self._matches = list(matches)

        if not self._matches:
            self._highlighted_idx = -1
            self._empty_lbl.setText(empty_text)
            self._scroll.setVisible(False)
            self._empty_row.setVisible(True)
            return

        self._empty_row.setVisible(False)
        self._scroll.setVisible(True)

        for row_idx, match in enumerate(self._matches):
            row = _QuickSearchRow(row_idx, match, self._list_host)
            row.activated.connect(self.item_activated.emit)
            row.hovered.connect(self.set_highlighted_index)
            self._list_lay.addWidget(row)
            self._rows.append(row)

        self.set_highlighted_index(0)

    def set_highlighted_index(self, index: int) -> None:
        if not self._rows or index < 0 or index >= len(self._rows):
            self._highlighted_idx = -1
            return
        self._highlighted_idx = index
        for idx, row in enumerate(self._rows):
            row.set_highlighted(idx == index)
        self._scroll.ensureWidgetVisible(self._rows[index], 0, 6)

    def move_highlight(self, delta: int) -> None:
        if not self._rows:
            return
        if self._highlighted_idx < 0:
            next_index = 0 if delta >= 0 else len(self._rows) - 1
        else:
            next_index = (self._highlighted_idx + delta) % len(self._rows)
        self.set_highlighted_index(next_index)

    def preferred_height(self) -> int:
        if not self._matches:
            return 72
        row_count = len(self._matches)
        content_height = row_count * _QuickSearchRow.ROW_HEIGHT + max(0, row_count - 1) * 3 + 16
        return min(content_height, self.MAX_HEIGHT)

    def apply_theme(self) -> None:
        apply_card_shadow(self, blur=26, y_offset=8)
        self._empty_icon.setPixmap(svg_pixmap("search", T.text_muted, size=15))
        for row in self._rows:
            row.apply_theme()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


class _QuickSearchEventFilter(QObject):
    """Bắt phím ↑/↓/Enter/Esc trong ô tìm kiếm và đóng popup khi người dùng bấm ra ngoài."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window

    @staticmethod
    def _is_descendant_of(widget: Optional[QWidget], ancestor: QWidget) -> bool:
        current = widget
        while current is not None:
            if current is ancestor:
                return True
            current = current.parentWidget()
        return False

    def eventFilter(self, watched_obj: QObject, event: QEvent) -> bool:
        window = self._window
        event_type = event.type()

        if watched_obj is window._search_input:
            if event_type == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                key = event.key()
                if key == Qt.Key.Key_Down:
                    if not window._search_popup.is_open():
                        window._open_search_popup(window._search_input.text(), show_when_empty=True)
                    else:
                        window._search_popup.move_highlight(1)
                    return True
                if key == Qt.Key.Key_Up:
                    if not window._search_popup.is_open():
                        window._open_search_popup(window._search_input.text(), show_when_empty=True)
                        matches = window._search_popup.matches()
                        if matches:
                            window._search_popup.set_highlighted_index(len(matches) - 1)
                    else:
                        window._search_popup.move_highlight(-1)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    window._activate_quick_search_selection()
                    return True
                if key == Qt.Key.Key_Escape:
                    if window._search_popup.is_open():
                        window._hide_search_popup()
                        return True
            elif event_type == QEvent.Type.FocusIn:
                set_dynamic_prop(window._search_box, "focused", True)
            elif event_type == QEvent.Type.FocusOut:
                set_dynamic_prop(window._search_box, "focused", False)
                focused_widget = QApplication.focusWidget()
                if not (
                    self._is_descendant_of(focused_widget, window._search_box)
                    or self._is_descendant_of(focused_widget, window._search_popup)
                ):
                    window._hide_search_popup()
            return False

        if window._search_popup.is_open():
            if event_type == QEvent.Type.MouseButtonPress and isinstance(watched_obj, QWidget):
                if not (
                    self._is_descendant_of(watched_obj, window._search_box)
                    or self._is_descendant_of(watched_obj, window._search_popup)
                ):
                    window._hide_search_popup()
            elif event_type == QEvent.Type.WindowDeactivate and watched_obj is window:
                window._hide_search_popup()

        return False
