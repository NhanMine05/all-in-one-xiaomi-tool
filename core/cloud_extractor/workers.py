"""Các PySide6 QThread worker nền cho tra cứu ROM, kiểm tra nguồn và trích xuất song song."""

from __future__ import annotations

import concurrent.futures
import hashlib
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QObject, QThread, Signal

from core.cloud_extractor.ota_payload import (
    OP_DISCARD,
    OP_ZERO,
    InstallOp,
    PayloadPartition,
    decompress_ota_op,
)
from core.cloud_extractor.rom_lookup import lookup_xiaomi_recovery_roms
from core.cloud_extractor.session import CloudItemInfo, CloudSession
from core.models import format_bytes

MIN_EXTRACT_WORKERS = 1
MAX_EXTRACT_WORKERS = 16
PROGRESS_EMIT_INTERVAL_SECONDS = 0.06
MAX_CONTIGUOUS_BATCH_BYTES = 4 * 1024 * 1024
SHA256_VERIFY_CHUNK_BYTES = 1024 * 1024
ZIP_EXTRACT_CHUNK_BYTES = 65_536
DIRECT_DOWNLOAD_CHUNK_BYTES = 512 * 1024


class RomLookupWorker(QThread):
    """Worker nền tra cứu danh sách link Recovery ROM Xiaomi mà không khóa giao diện."""

    finished_ok = Signal(list)  # List[RomLookupEntry]
    failed = Signal(str)

    def __init__(self, query: str, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.query = query

    def run(self) -> None:
        try:
            entries = lookup_xiaomi_recovery_roms(self.query)
            self.finished_ok.emit(entries)
        except Exception as exc:
            self.failed.emit(str(exc))


class CloudInspectWorker(QThread):
    """Worker mở và đọc mục lục nguồn HTTP-Range hoặc tệp .zip / payload.bin cục bộ."""

    finished_ok = Signal(object, object)  # (CloudSession, CloudSourceInfo)
    failed = Signal(str)

    def __init__(self, source: str, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.source = source

    def run(self) -> None:
        session = CloudSession(self.source)
        try:
            source_info = session.open()
            self.finished_ok.emit(session, source_info)
        except Exception as exc:
            session.close()
            self.failed.emit(str(exc))


@dataclass
class CloudExtractSummary:
    succeeded: int
    total: int
    elapsed_sec: float
    downloaded_bytes: int
    source_total_bytes: int
    cancelled: bool
    output_dir: Path
    extracted_paths: List[Path] = field(default_factory=list)


def _group_contiguous_operations(
    operations: List[InstallOp],
    max_batch_bytes: int = MAX_CONTIGUOUS_BATCH_BYTES,
) -> List[List[InstallOp]]:
    """Gom các InstallOp nằm liền kề nhau trên luồng blob thành cụm tối đa 4 MB để giảm số request HTTP Range."""
    sorted_ops = sorted(
        [op for op in operations if op.op_type not in (OP_ZERO, OP_DISCARD) and op.data_length > 0],
        key=lambda op: op.data_offset,
    )

    batches: List[List[InstallOp]] = []
    current_batch: List[InstallOp] = []
    current_end_offset = -1
    current_batch_bytes = 0

    for op in sorted_ops:
        can_merge = (
            bool(current_batch)
            and op.data_offset == current_end_offset
            and (current_batch_bytes + op.data_length) <= max_batch_bytes
        )
        if can_merge:
            current_batch.append(op)
            current_end_offset += op.data_length
            current_batch_bytes += op.data_length
        else:
            if current_batch:
                batches.append(current_batch)
            current_batch = [op]
            current_end_offset = op.data_offset + op.data_length
            current_batch_bytes = op.data_length

    if current_batch:
        batches.append(current_batch)
    return batches


class CloudExtractWorker(QThread):
    """Worker trích xuất song song phân vùng OTA / tệp ZIP / tải trực tiếp có hỗ trợ hủy an toàn."""

    progress_changed = Signal(float, float, int, int, str)  # pct, speed_bps, done_bytes, target_bytes, label
    item_status_changed = Signal(int, str, str)             # item_index, status_code, detail
    log_message = Signal(str, str)                          # level, message
    finished_summary = Signal(object)                       # CloudExtractSummary

    def __init__(
        self,
        session: CloudSession,
        items: List[CloudItemInfo],
        output_dir: Path,
        workers: int = 4,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.items = items
        self.output_dir = output_dir
        self.workers = max(MIN_EXTRACT_WORKERS, min(MAX_EXTRACT_WORKERS, workers))
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        started_at = time.time()
        initial_network_bytes = self.session.http_client.total_downloaded if self.session.http_client else 0
        total_target_bytes = sum(
            (item.comp_size if item.kind == "payload_part" else item.orig_size) for item in self.items
        )
        completed_bytes = 0
        progress_lock = threading.Lock()
        last_emit_time = 0.0
        succeeded_count = 0
        saved_paths: List[Path] = []

        def report_progress(delta_bytes: int, label: str) -> None:
            nonlocal completed_bytes, last_emit_time
            with progress_lock:
                completed_bytes = max(0, completed_bytes + delta_bytes)
                now = time.time()
                # Giới hạn tần suất phát signal để tránh làm nghẽn vòng lặp sự kiện Qt
                if now - last_emit_time < PROGRESS_EMIT_INTERVAL_SECONDS and completed_bytes < total_target_bytes:
                    return
                last_emit_time = now
                percent = (
                    min(100.0, (completed_bytes * 100.0 / total_target_bytes))
                    if total_target_bytes > 0
                    else 100.0
                )
                speed_bps = completed_bytes / max(0.001, now - started_at)
                self.progress_changed.emit(percent, speed_bps, completed_bytes, total_target_bytes, label)

        self.output_dir.mkdir(parents=True, exist_ok=True)

        for item in self.items:
            if self.is_cancelled():
                break
            self.item_status_changed.emit(item.index, "downloading", "")
            try:
                if item.kind == "payload_part" and item.payload_part is not None:
                    output_path, sha_valid = self._extract_payload_part(item.payload_part, report_progress)
                    if sha_valid is True:
                        status_code = "done_sha_ok"
                    elif sha_valid is False:
                        status_code = "done_sha_warn"
                    else:
                        status_code = "done"
                elif item.kind == "zip_entry" and item.zip_member is not None:
                    output_path = self._extract_zip_entry(item.zip_member, item.orig_size, report_progress)
                    status_code = "done"
                else:
                    output_path = self._extract_direct(item.output_filename, report_progress)
                    status_code = "done"

                saved_paths.append(output_path)
                succeeded_count += 1
                self.item_status_changed.emit(item.index, status_code, str(output_path))
                self.log_message.emit(
                    "OK",
                    f"{item.name} -> {output_path} ({format_bytes(item.orig_size)})",
                )
            except InterruptedError:
                self.item_status_changed.emit(item.index, "cancelled", "")
                break
            except Exception as exc:
                self.item_status_changed.emit(item.index, "error", str(exc))
                self.log_message.emit("ERROR", f"{item.name}: {exc}")

        elapsed_seconds = time.time() - started_at
        downloaded_bytes = (
            (self.session.http_client.total_downloaded - initial_network_bytes)
            if self.session.http_client is not None
            else 0
        )
        self.finished_summary.emit(
            CloudExtractSummary(
                succeeded=succeeded_count,
                total=len(self.items),
                elapsed_sec=elapsed_seconds,
                downloaded_bytes=max(0, downloaded_bytes),
                source_total_bytes=self.session.total_size,
                cancelled=self.is_cancelled(),
                output_dir=self.output_dir,
                extracted_paths=saved_paths,
            )
        )

    def _verify_file_sha256(self, file_path: Path, expected_digest: bytes) -> bool:
        """Tính lại SHA-256 của ảnh phân vùng sau khi ghi xong để xác nhận toàn vẹn dữ liệu."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as verify_file:
            while True:
                if self.is_cancelled():
                    file_path.unlink(missing_ok=True)
                    raise InterruptedError("Cancelled")
                chunk = verify_file.read(SHA256_VERIFY_CHUNK_BYTES)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.digest() == expected_digest

    def _extract_payload_part(
        self,
        partition: PayloadPartition,
        on_bytes: Callable[[int, str], None],
    ) -> Tuple[Path, Optional[bool]]:
        assert self.session.manifest is not None
        block_size = self.session.manifest.block_size
        output_path = self.output_dir / f"{partition.name}.img"
        file_lock = threading.Lock()
        batches = _group_contiguous_operations(partition.operations)
        label = f"{partition.name}.img"

        try:
            with open(output_path, "wb") as output_file:
                if partition.size_bytes > 0:
                    # Cấp phát kích thước đích trước để các vùng ZERO/DISCARD mặc định là byte 0
                    output_file.truncate(partition.size_bytes)

                def process_batch(batch: List[InstallOp]) -> None:
                    if self.is_cancelled():
                        raise InterruptedError("Cancelled")
                    batch_start_offset = self.session.payload_blob_offset + batch[0].data_offset
                    batch_length = sum(op.data_length for op in batch)
                    blob = self.session.read_slice(
                        batch_start_offset,
                        batch_length,
                        progress_cb=lambda byte_count: on_bytes(byte_count, label),
                        cancel_check=self.is_cancelled,
                    )
                    blob_cursor = 0
                    for op in batch:
                        if self.is_cancelled():
                            raise InterruptedError("Cancelled")
                        raw_op_bytes = blob[blob_cursor : blob_cursor + op.data_length]
                        blob_cursor += op.data_length
                        plain_bytes = decompress_ota_op(op, raw_op_bytes)
                        plain_offset = 0
                        # Dùng file_lock vì nhiều luồng cùng seek/write vào một file đích
                        with file_lock:
                            for extent in op.dst_extents:
                                extent_bytes = extent.num_blocks * block_size
                                chunk = plain_bytes[plain_offset : plain_offset + extent_bytes]
                                output_file.seek(extent.start_block * block_size)
                                output_file.write(chunk)
                                plain_offset += extent_bytes

                effective_workers = max(1, min(self.workers, len(batches) or 1))
                with concurrent.futures.ThreadPoolExecutor(max_workers=effective_workers) as pool:
                    futures = [pool.submit(process_batch, batch) for batch in batches]
                    for future in concurrent.futures.as_completed(futures):
                        future.result()
        except InterruptedError:
            output_path.unlink(missing_ok=True)
            raise

        if partition.sha256_hash:
            return output_path, self._verify_file_sha256(output_path, partition.sha256_hash)
        return output_path, None

    def _extract_zip_entry(
        self,
        member_name: str,
        orig_size: int,
        on_bytes: Callable[[int, str], None],
    ) -> Path:
        del orig_size
        assert self.session.zip_file is not None
        base_name = os.path.basename(member_name)
        output_path = self.output_dir / base_name
        if output_path.exists() and len(self.items) > 1:
            # Nếu trích nhiều tệp trùng tên ở thư mục khác nhau, giữ đường dẫn tương đối an toàn
            safe_relative = Path(*[part for part in Path(member_name).parts if part not in ("..", "/", "\\")])
            output_path = self.output_dir / safe_relative
            output_path.parent.mkdir(parents=True, exist_ok=True)

        with self.session.zip_file.open(member_name, "r") as source_stream, open(output_path, "wb") as dest_file:
            while True:
                if self.is_cancelled():
                    dest_file.close()
                    output_path.unlink(missing_ok=True)
                    raise InterruptedError("Cancelled")
                chunk = source_stream.read(ZIP_EXTRACT_CHUNK_BYTES)
                if not chunk:
                    break
                dest_file.write(chunk)
                on_bytes(len(chunk), base_name)
        return output_path

    def _extract_direct(
        self,
        filename: str,
        on_bytes: Callable[[int, str], None],
    ) -> Path:
        output_path = self.output_dir / filename
        if self.session.is_url and self.session.http_client is not None:
            downloaded = 0
            total_size = self.session.total_size
            with open(output_path, "wb") as dest_file:
                while downloaded < total_size:
                    if self.is_cancelled():
                        dest_file.close()
                        output_path.unlink(missing_ok=True)
                        raise InterruptedError("Cancelled")
                    step_bytes = min(DIRECT_DOWNLOAD_CHUNK_BYTES, total_size - downloaded)
                    chunk = self.session.http_client.fetch_range(
                        downloaded,
                        step_bytes,
                        progress_cb=lambda byte_count: on_bytes(byte_count, filename),
                        cancel_check=self.is_cancelled,
                    )
                    dest_file.write(chunk)
                    downloaded += len(chunk)
        elif self.session.local_path is not None:
            shutil.copy2(self.session.local_path, output_path)
            on_bytes(self.session.total_size, filename)
        return output_path
