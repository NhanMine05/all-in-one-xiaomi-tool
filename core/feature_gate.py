"""Cơ chế ẩn tính năng riêng và mở khóa bằng tệp khóa cá nhân xác thực SHA-256.

Mã nguồn công khai chỉ lưu mã băm SHA-256 (không thể đảo ngược ra nội dung tệp khóa),
nên chỉ người sở hữu tệp `aio_owner.key` mới bật được các trang bị ẩn mặc định.
"""

from __future__ import annotations

import hashlib
import hmac
import shutil
import sys
from pathlib import Path
from typing import FrozenSet, Optional

from core.models import get_app_root

OWNER_KEY_FILENAME = "aio_owner.key"
OWNER_KEY_MAX_BYTES = 4096

# Mã băm SHA-256 (sau chuẩn hóa CRLF -> LF & strip) của tệp khóa cá nhân c:\antigravity\aio_owner.key
OWNER_KEY_SHA256 = "e4e0cc85242f08fb75b009aa89b566f26f201f3bce5ca8dff361e28e299754a6"

# Danh sách các trang bị ẩn mặc định với người dùng công khai khi chưa có tệp kích hoạt hợp lệ
GATED_PAGE_KEYS: FrozenSet[str] = frozenset({"vendor_boot", "abl_patcher", "toolkit"})


def _normalize_key_bytes(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n").strip()


def compute_key_digest(raw: bytes) -> str:
    """Tính mã băm SHA-256 chuẩn hóa cho nội dung tệp khóa."""
    return hashlib.sha256(_normalize_key_bytes(raw)).hexdigest()


def verify_owner_key_file(path: Path) -> bool:
    """Kiểm tra tệp khóa có tồn tại, kích thước hợp lệ và khớp mã SHA-256 chủ sở hữu hay không."""
    try:
        if not path.is_file():
            return False
        size = path.stat().st_size
        if size <= 0 or size > OWNER_KEY_MAX_BYTES:
            return False
        digest = compute_key_digest(path.read_bytes())
        return hmac.compare_digest(digest, OWNER_KEY_SHA256)
    except OSError:
        return False


def get_owner_key_path(app_root: Optional[Path] = None) -> Path:
    """Đường dẫn lưu tệp khóa kích hoạt cạnh thư mục ứng dụng (hoặc XDG data dir trên Linux)."""
    base = Path(app_root) if app_root is not None else get_app_root()
    return base / OWNER_KEY_FILENAME


def _candidate_key_paths(app_root: Optional[Path] = None) -> list[Path]:
    paths = [get_owner_key_path(app_root)]
    # Khi chạy bản đóng gói .exe / ELF, kiểm tra thêm tệp đặt trực tiếp cạnh file thực thi
    if app_root is None and getattr(sys, "frozen", False):
        exe_key = Path(sys.executable).resolve().parent / OWNER_KEY_FILENAME
        if exe_key not in paths:
            paths.append(exe_key)
    return paths


def is_owner_unlocked(app_root: Optional[Path] = None) -> bool:
    """Trả về True nếu phát hiện tệp `aio_owner.key` hợp lệ đặt cạnh ứng dụng."""
    return any(verify_owner_key_file(candidate) for candidate in _candidate_key_paths(app_root))


def activate_owner_key_file(source_path: Path, app_root: Optional[Path] = None) -> bool:
    """Xác thực tệp khóa kéo-thả vào app; nếu hợp lệ thì sao chép vào thư mục ứng dụng để giữ trạng thái."""
    source = Path(source_path)
    if not verify_owner_key_file(source):
        return False
    dest = get_owner_key_path(app_root)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != dest.resolve():
            shutil.copy2(source, dest)
    except OSError:
        # Kể cả khi thư mục không ghi được, phiên hiện tại vẫn mở khóa hợp lệ
        pass
    return True


def deactivate_owner_key(app_root: Optional[Path] = None) -> bool:
    """Xóa tệp khóa đã lưu trong thư mục ứng dụng để ẩn lại ngay các tính năng riêng."""
    removed = False
    for candidate in _candidate_key_paths(app_root):
        if candidate.is_file():
            try:
                candidate.unlink()
                removed = True
            except OSError:
                pass
    return removed
