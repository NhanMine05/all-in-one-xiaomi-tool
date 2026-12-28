"""Trang CMD / Terminal tích hợp sẵn biến môi trường PATH cho ADB, Fastboot và bộ công cụ K100."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont, QKeyEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.i18n import I18nManager
from core.k100_toolkit import get_default_k100_root
from core.models import IS_WINDOWS, get_app_root
from core.tool_manager import ToolManager
from ui.theme import apply_card_shadow
from ui.widgets import set_themed_icon

CONSOLE_MAX_BLOCKS = 8000
TERMINAL_FONT_SIZE = 10
SHELL_TERMINATE_TIMEOUT_MS = 1200
SHELL_KILL_TIMEOUT_MS = 800
SHELL_QUOTE_CHARS = (" ", "\t", "&", "(", ")", "^", ";")
WINDOWS_CMD_ARGS = ["/K", "chcp 65001 >nul"]


def collect_tool_path_dirs(tool_manager: ToolManager) -> List[str]:
    """Thu thập danh sách thư mục chứa binary công cụ tồn tại thực tế để ưu tiên đưa lên đầu PATH."""
    candidate_dirs: List[Path] = []
    platform_tools_dir, _ok, _missing = tool_manager.resolve_platform_tools_dir()
    if platform_tools_dir and platform_tools_dir.is_dir():
        candidate_dirs.append(platform_tools_dir)
    if tool_manager.bin_dir.is_dir():
        candidate_dirs.append(tool_manager.bin_dir)
    k100_bin_dir = get_default_k100_root() / "bin"
    if k100_bin_dir.is_dir():
        candidate_dirs.append(k100_bin_dir)
    k100_scrcpy_dir = k100_bin_dir / "scrcpy"
    if k100_scrcpy_dir.is_dir():
        candidate_dirs.append(k100_scrcpy_dir)

    seen_keys: set[str] = set()
    unique_dirs: List[str] = []
    for path_obj in candidate_dirs:
        path_str = str(path_obj)
        dedup_key = path_str.lower() if IS_WINDOWS else path_str
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            unique_dirs.append(path_str)
    return unique_dirs


def build_shell_env_dict(tool_manager: ToolManager) -> Dict[str, str]:
    """Tạo dict biến môi trường có sẵn PATH công cụ và đường dẫn log ADB tách biệt."""
    env = dict(os.environ)
    extra_dirs = collect_tool_path_dirs(tool_manager)
    if extra_dirs:
        existing_path = env.get("PATH", "")
        env["PATH"] = os.pathsep.join(extra_dirs + ([existing_path] if existing_path else []))
    tmp_dir = get_app_root() / "_tmp"
    try:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        env["ANDROID_ADB_LOG_PATH"] = str(tmp_dir / "adb.log")
    except OSError:
        pass
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def format_dropped_paths(urls) -> str:
    """Chuyển danh sách URL kéo-thả thành chuỗi đường dẫn an toàn cho dòng lệnh (tự bọc ngoặc kép nếu có ký tự đặc biệt)."""
    formatted: List[str] = []
    for url in urls:
        local_path = url.toLocalFile()
        if not local_path:
            continue
        path_str = str(Path(local_path))
        if any(char in path_str for char in SHELL_QUOTE_CHARS):
            formatted.append(f'"{path_str}"')
        else:
            formatted.append(path_str)
    return " ".join(formatted)


class _DropTextEdit(QPlainTextEdit):
    """Khung hiển thị output chỉ đọc nhưng nhận kéo-thả tệp để chèn đường dẫn xuống ô nhập lệnh."""

    files_dropped = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            dropped_text = format_dropped_paths(event.mimeData().urls())
            if dropped_text:
                self.files_dropped.emit(dropped_text)
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class _CommandLineEdit(QLineEdit):
    """Ô nhập lệnh hỗ trợ lịch sử mũi tên Lên/Xuống, phím tắt Ctrl+L xóa màn hình và kéo-thả tệp."""

    clear_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._history: List[str] = []
        self._hist_idx: int = 0
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            dropped_text = format_dropped_paths(event.mimeData().urls())
            if dropped_text:
                self.insert_dropped_text(dropped_text)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def insert_dropped_text(self, text: str) -> None:
        current_text = self.text()
        if current_text and not current_text.endswith((" ", "\t", "=", '"')):
            self.setText(f"{current_text} {text}")
        else:
            self.setText(f"{current_text}{text}")
        self.setCursorPosition(len(self.text()))
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def push_history(self, command: str) -> None:
        cleaned = command.strip()
        if not cleaned:
            return
        if not self._history or self._history[-1] != cleaned:
            self._history.append(cleaned)
        self._hist_idx = len(self._history)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        modifiers = event.modifiers()
        if key == Qt.Key.Key_L and (modifiers & Qt.KeyboardModifier.ControlModifier):
            self.clear_requested.emit()
            return
        if key == Qt.Key.Key_Up:
            if self._history and self._hist_idx > 0:
                self._hist_idx -= 1
                self.setText(self._history[self._hist_idx])
                self.setCursorPosition(len(self.text()))
            return
        if key == Qt.Key.Key_Down:
            if self._history and self._hist_idx < len(self._history) - 1:
                self._hist_idx += 1
                self.setText(self._history[self._hist_idx])
                self.setCursorPosition(len(self.text()))
            else:
                self._hist_idx = len(self._history)
                self.clear()
            return
        super().keyPressEvent(event)


class TerminalPage(QWidget):
    """Tab CMD / Shell tương tác tích hợp sẵn PATH cho adb/fastboot và bộ lệnh nhanh."""

    QUICK_COMMANDS = (
        ("adb devices", "adb devices"),
        ("fastboot devices", "fastboot devices"),
        ("fastboot oem device-info", "fastboot oem device-info"),
        ("fastboot getvar all", "fastboot getvar all"),
    )

    def __init__(
        self,
        i18n: I18nManager,
        tool_manager: ToolManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.i18n = i18n
        self.tool_manager = tool_manager
        self._cwd: Path = get_app_root()
        self._process: Optional[QProcess] = None
        self._started_once: bool = False

        self._build_ui()
        self.setAcceptDrops(True)
        self.retranslate()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 12, 16, 12)
        root_layout.setSpacing(10)

        root_layout.addWidget(self._build_toolbar_panel())
        root_layout.addWidget(self._build_console_panel(), 1)

    def _build_toolbar_panel(self) -> QFrame:
        """Dựng thanh công cụ phía trên: thư mục làm việc, nút điều khiển shell và lệnh chạy nhanh."""
        toolbar_panel = QFrame()
        toolbar_panel.setProperty("panel", True)
        apply_card_shadow(toolbar_panel, blur=16, y_offset=4)
        panel_layout = QVBoxLayout(toolbar_panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        cwd_row = QHBoxLayout()
        cwd_row.setSpacing(8)
        self._cwd_lbl = QLabel()
        self._cwd_lbl.setProperty("role", "secondary")
        self._cwd_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self._btn_cwd = QPushButton()
        self._btn_cwd.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._btn_cwd, "folder", "text_primary", size=14)
        self._btn_cwd.clicked.connect(self._choose_cwd)

        self._btn_external = QPushButton()
        self._btn_external.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._btn_external, "external_link", "text_primary", size=14)
        self._btn_external.clicked.connect(self._open_external_cmd)

        self._btn_restart = QPushButton()
        self._btn_restart.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._btn_restart, "refresh", "text_primary", size=14)
        self._btn_restart.clicked.connect(self.restart_shell)

        self._btn_stop = QPushButton()
        self._btn_stop.setProperty("variant", "danger")
        self._btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_stop.clicked.connect(self.stop_shell)

        cwd_row.addWidget(self._cwd_lbl, 1)
        cwd_row.addWidget(self._btn_cwd)
        cwd_row.addWidget(self._btn_external)
        cwd_row.addWidget(self._btn_restart)
        cwd_row.addWidget(self._btn_stop)
        panel_layout.addLayout(cwd_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        self._quick_lbl = QLabel()
        self._quick_lbl.setProperty("role", "secondary")
        quick_row.addWidget(self._quick_lbl)
        for label, command in self.QUICK_COMMANDS:
            quick_btn = QPushButton(label)
            quick_btn.setProperty("variant", "subtle")
            quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            quick_btn.clicked.connect(
                lambda _checked=False, cmd=command: self.send_command(cmd)
            )
            quick_row.addWidget(quick_btn)
        quick_row.addStretch(1)

        self._btn_copy = QPushButton()
        self._btn_copy.setProperty("variant", "subtle")
        self._btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._btn_copy, "copy", "text_secondary", size=13)
        self._btn_copy.clicked.connect(self._copy_output)

        self._btn_clear = QPushButton()
        self._btn_clear.setProperty("variant", "subtle")
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        set_themed_icon(self._btn_clear, "trash", "text_secondary", size=13)
        self._btn_clear.clicked.connect(self._output_clear)

        quick_row.addWidget(self._btn_copy)
        quick_row.addWidget(self._btn_clear)
        panel_layout.addLayout(quick_row)
        return toolbar_panel

    def _build_console_panel(self) -> QFrame:
        """Dựng màn hình xuất kết quả monospace và thanh nhập lệnh ở đáy."""
        console_frame = QFrame()
        console_frame.setProperty("panel", True)
        apply_card_shadow(console_frame, blur=16, y_offset=4)
        console_layout = QVBoxLayout(console_frame)
        console_layout.setContentsMargins(14, 12, 14, 12)
        console_layout.setSpacing(8)

        mono_font = QFont("Cascadia Mono" if IS_WINDOWS else "Monospace", TERMINAL_FONT_SIZE)
        mono_font.setStyleHint(QFont.StyleHint.Monospace)

        self._output = _DropTextEdit()
        self._output.setObjectName("LogConsole")
        self._output.setReadOnly(True)
        self._output.setMaximumBlockCount(CONSOLE_MAX_BLOCKS)
        self._output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._output.files_dropped.connect(self._on_files_dropped)
        self._output.setFont(mono_font)
        console_layout.addWidget(self._output, 1)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self._prompt_lbl = QLabel(">")
        self._prompt_lbl.setProperty("role", "accent")
        self._prompt_lbl.setFont(mono_font)

        self._input = _CommandLineEdit()
        self._input.setFont(mono_font)
        self._input.returnPressed.connect(self._on_submit)
        self._input.clear_requested.connect(self._output_clear)

        self._btn_send = QPushButton()
        self._btn_send.setProperty("variant", "primary")
        self._btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_send.clicked.connect(self._on_submit)

        input_row.addWidget(self._prompt_lbl)
        input_row.addWidget(self._input, 1)
        input_row.addWidget(self._btn_send)
        console_layout.addLayout(input_row)
        return console_frame

    def retranslate(self) -> None:
        translate = self.i18n.t
        self._cwd_lbl.setText(f"{translate('terminal.cwd_label')}: {self._cwd}")
        self._btn_cwd.setText(translate("terminal.change_cwd"))
        self._btn_external.setText(translate("terminal.open_external"))
        self._btn_restart.setText(translate("terminal.restart"))
        self._btn_stop.setText(translate("terminal.stop"))
        self._quick_lbl.setText(translate("terminal.quick_label"))
        self._btn_copy.setText(translate("common.copy"))
        self._btn_clear.setText(translate("common.clear"))
        self._btn_send.setText(translate("terminal.send"))
        self._input.setPlaceholderText(translate("terminal.placeholder"))

    def ensure_started(self) -> None:
        """Khởi động lười (lazy start) shell tương tác khi người dùng mở tab Terminal lần đầu."""
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            return
        if not self._started_once:
            self._started_once = True
        self._start_shell()

    def _start_shell(self) -> None:
        self.stop_shell()
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setWorkingDirectory(str(self._cwd))

        qt_env = QProcessEnvironment()
        for key, value in build_shell_env_dict(self.tool_manager).items():
            qt_env.insert(key, value)
        process.setProcessEnvironment(qt_env)
        process.readyReadStandardOutput.connect(self._on_ready_read)
        process.finished.connect(self._on_shell_finished)

        if IS_WINDOWS:
            process.start("cmd.exe", WINDOWS_CMD_ARGS)
        else:
            shell_path = "/bin/bash" if Path("/bin/bash").exists() else "/bin/sh"
            process.start(shell_path, [])

        self._process = process
        self._append_text(f"[{self.i18n.t('terminal.started')}] CWD: {self._cwd}\n")
        extra_paths = collect_tool_path_dirs(self.tool_manager)
        if extra_paths:
            self._append_text(f"[PATH+] {'; '.join(extra_paths)}\n\n")

    def restart_shell(self) -> None:
        self._output.clear()
        self._start_shell()

    def stop_shell(self) -> None:
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.terminate()
            if not self._process.waitForFinished(SHELL_TERMINATE_TIMEOUT_MS):
                self._process.kill()
                self._process.waitForFinished(SHELL_KILL_TIMEOUT_MS)
        self._process = None

    def shutdown(self) -> None:
        self.stop_shell()

    def is_busy(self) -> bool:
        return False

    def send_command(self, command: str) -> None:
        self.ensure_started()
        if not self._process or self._process.state() == QProcess.ProcessState.NotRunning:
            return
        cleaned = command.strip()
        if not cleaned:
            return
        self._input.push_history(cleaned)
        newline = "\r\n" if IS_WINDOWS else "\n"
        self._process.write((cleaned + newline).encode("utf-8"))

    def _on_files_dropped(self, text: str) -> None:
        self._input.insert_dropped_text(text)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            dropped_text = format_dropped_paths(event.mimeData().urls())
            if dropped_text:
                self._input.insert_dropped_text(dropped_text)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _on_submit(self) -> None:
        raw_text = self._input.text()
        self._input.clear()
        if not raw_text.strip():
            return
        if raw_text.strip().lower() in ("cls", "clear"):
            self._output_clear()
            return
        self.send_command(raw_text)

    def _on_ready_read(self) -> None:
        if not self._process:
            return
        raw_bytes = bytes(self._process.readAllStandardOutput())
        if not raw_bytes:
            return
        decoded = (
            raw_bytes.decode("utf-8", errors="replace")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )
        self._append_text(decoded)

    def _on_shell_finished(self, exit_code: int, _status) -> None:
        self._append_text(f"\n[{self.i18n.t('terminal.exited', code=exit_code)}]\n")

    def _append_text(self, text: str) -> None:
        cursor = self._output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self._output.setTextCursor(cursor)
        self._output.ensureCursorVisible()

    def _output_clear(self) -> None:
        self._output.clear()

    def _copy_output(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(self._output.toPlainText())

    def _choose_cwd(self) -> None:
        selected_folder = QFileDialog.getExistingDirectory(
            self, self.i18n.t("terminal.change_cwd"), str(self._cwd)
        )
        if not selected_folder:
            return
        self._cwd = Path(selected_folder)
        self._cwd_lbl.setText(f"{self.i18n.t('terminal.cwd_label')}: {self._cwd}")
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            if IS_WINDOWS:
                self.send_command(f'cd /d "{self._cwd}"')
            else:
                self.send_command(f'cd "{self._cwd}"')

    def _open_external_cmd(self) -> None:
        env = build_shell_env_dict(self.tool_manager)
        if IS_WINDOWS:
            subprocess.Popen(
                ["cmd.exe", *WINDOWS_CMD_ARGS],
                cwd=str(self._cwd),
                env=env,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        else:
            terminal_cmd = os.environ.get("TERMINAL") or "x-terminal-emulator"
            try:
                subprocess.Popen([terminal_cmd], cwd=str(self._cwd), env=env)
            except OSError:
                self._append_text(
                    f"[WARN] Could not launch external terminal ({terminal_cmd}).\n"
                )
