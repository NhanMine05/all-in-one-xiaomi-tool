"""Phiên làm việc thống nhất cho nguồn Cloud HTTP-Range và tệp ZIP/payload.bin cục bộ."""

from __future__ import annotations

import io
import os
import struct
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from core.cloud_extractor.http_range import HttpFileView, HttpRangeClient
from core.cloud_extractor.ota_payload import (
    PAYLOAD_MAGIC,
    PayloadManifest,
    PayloadPartition,
    parse_payload_manifest,
)

ZIP_LOCAL_HEADER_MAGIC = b"PK\x03\x04"
ZIP_LOCAL_HEADER_SIZE = 30
HTTP_STREAM_BUFFER_BYTES = 128 * 1024
PAYLOAD_HEADER_MIN_SIZE = 20
PAYLOAD_HEADER_V2_SIZE = 24


@dataclass
class CloudItemInfo:
    index: int
    name: str
    output_filename: str
    orig_size: int
    comp_size: int
    kind: str  # "payload_part" | "zip_entry" | "direct"
    payload_part: Optional[PayloadPartition] = None
    zip_member: Optional[str] = None


@dataclass
class CloudSourceInfo:
    source: str
    is_url: bool
    mode: str  # "zip_payload" | "payload" | "zip" | "direct"
    total_size: int
    security_patch: str = ""
    metadata_text: str = ""
    # Giữ nguyên tên trường metadata_Read_bytes để tương thích với UI hiện có
    metadata_Read_bytes: int = 0
    items: List[CloudItemInfo] = field(default_factory=list)


def get_zip_member_raw_offset(stream: io.IOBase, zip_info: zipfile.ZipInfo) -> int:
    """Tính offset bắt đầu dữ liệu thô của một tệp lưu không nén (ZIP_STORED) trong tệp ZIP."""
    stream.seek(zip_info.header_offset)
    local_header = stream.read(ZIP_LOCAL_HEADER_SIZE)
    if len(local_header) < ZIP_LOCAL_HEADER_SIZE or local_header[:4] != ZIP_LOCAL_HEADER_MAGIC:
        raise ValueError("Invalid ZIP local file header.")
    filename_len, extra_len = struct.unpack("<HH", local_header[26:30])
    return zip_info.header_offset + ZIP_LOCAL_HEADER_SIZE + filename_len + extra_len


class CloudSession:
    """Quản lý phiên đọc HTTP-Range hoặc tệp cục bộ phục vụ kiểm tra mục lục và trích xuất phân vùng."""

    def __init__(self, source: str) -> None:
        self.source = source.strip().strip('"').strip("'")
        self.is_url = self.source.lower().startswith(("http://", "https://"))
        self.http_client: Optional[HttpRangeClient] = None
        self.local_path: Optional[Path] = None
        self.stream: Optional[io.IOBase] = None
        self.zip_file: Optional[zipfile.ZipFile] = None
        self.total_size = 0

        self.mode = ""
        self.payload_base_offset = 0
        self.payload_blob_offset = 0
        self.manifest: Optional[PayloadManifest] = None
        self.info: Optional[CloudSourceInfo] = None

    def open(self) -> CloudSourceInfo:
        """Mở nguồn dữ liệu, tự nhận diện chế độ payload / zip_payload / zip / direct."""
        if self.is_url:
            self.http_client = HttpRangeClient(self.source)
            self.total_size = self.http_client.size
            self.stream = io.BufferedReader(HttpFileView(self.http_client), buffer_size=HTTP_STREAM_BUFFER_BYTES)
        else:
            local_file = Path(self.source)
            if not local_file.is_file():
                raise FileNotFoundError(f"File not found: {self.source}")
            self.local_path = local_file
            self.total_size = local_file.stat().st_size
            self.stream = open(local_file, "rb")

        self.stream.seek(0)
        magic = self.stream.read(4)
        if magic == PAYLOAD_MAGIC:
            self.mode = "payload"
            self.payload_base_offset = 0
            self.payload_blob_offset, self.manifest = self._load_payload_header(0)
            self.info = self._build_info()
            return self.info

        try:
            self.zip_file = zipfile.ZipFile(self.stream, "r")
        except zipfile.BadZipFile:
            self.mode = "direct"
            self.info = self._build_info()
            return self.info

        member_names = self.zip_file.namelist()
        payload_candidates = [name for name in member_names if name == "payload.bin" or name.endswith("/payload.bin")]
        if payload_candidates:
            payload_entry = self.zip_file.getinfo(payload_candidates[0])
            # Chỉ có thể đọc trực tiếp qua HTTP Range khi payload.bin được lưu không nén (ZIP_STORED)
            if payload_entry.compress_type == zipfile.ZIP_STORED:
                self.mode = "zip_payload"
                self.payload_base_offset = get_zip_member_raw_offset(self.stream, payload_entry)
                self.payload_blob_offset, self.manifest = self._load_payload_header(self.payload_base_offset)
                self.info = self._build_info()
                return self.info

        self.mode = "zip"
        self.info = self._build_info()
        return self.info

    def read_slice(
        self,
        abs_offset: int,
        length: int,
        progress_cb: Optional[Callable[[int], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> bytes:
        """Đọc lát cắt byte tuyệt đối từ HTTP Range hoặc tệp cục bộ (an toàn khi gọi song song từ nhiều luồng)."""
        if self.is_url and self.http_client is not None:
            return self.http_client.fetch_range(
                abs_offset,
                length,
                progress_cb=progress_cb,
                cancel_check=cancel_check,
            )

        assert self.local_path is not None
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")
        with open(self.local_path, "rb") as local_file:
            local_file.seek(abs_offset)
            data = local_file.read(length)
        if progress_cb and data:
            progress_cb(len(data))
        return data

    def _load_payload_header(self, base_offset: int) -> Tuple[int, PayloadManifest]:
        """Đọc phần đầu CrAU của payload.bin để tìm vị trí bắt đầu blob dữ liệu và phân tích manifest."""
        header = self.read_slice(base_offset, PAYLOAD_HEADER_V2_SIZE)
        if len(header) < PAYLOAD_HEADER_MIN_SIZE or header[:4] != PAYLOAD_MAGIC:
            raise ValueError("Invalid Android OTA payload.bin header (missing CrAU magic).")

        format_version = struct.unpack(">Q", header[4:12])[0]
        manifest_size = struct.unpack(">Q", header[12:20])[0]
        if format_version == 1:
            metadata_sig_size = 0
            manifest_offset = PAYLOAD_HEADER_MIN_SIZE
        elif format_version >= 2:
            metadata_sig_size = struct.unpack(">I", header[20:24])[0]
            manifest_offset = PAYLOAD_HEADER_V2_SIZE
        else:
            raise ValueError(f"Unsupported payload.bin version: {format_version}")

        raw_manifest = self.read_slice(base_offset + manifest_offset, manifest_size)
        blob_offset = base_offset + manifest_offset + manifest_size + metadata_sig_size
        return blob_offset, parse_payload_manifest(raw_manifest)

    def _read_zip_metadata_text(self) -> str:
        """Đọc metadata Android OTA nhỏ bên trong ZIP (nếu tồn tại) để hiển thị thông tin ROM."""
        if self.zip_file is None:
            return ""
        sections: List[str] = []
        for member_name in self.zip_file.namelist():
            if member_name.endswith("META-INF/com/android/metadata") or member_name.endswith("payload_properties.txt"):
                try:
                    raw_text = self.zip_file.read(member_name).decode("utf-8", errors="replace").strip()
                    if raw_text:
                        sections.append(f"[{member_name}]\n{raw_text}")
                except Exception:
                    pass
        return "\n\n".join(sections)

    def _guess_direct_filename(self) -> str:
        if self.is_url and self.http_client is not None:
            unquoted_path = urllib.parse.unquote(self.http_client.parsed.path)
            filename = os.path.basename(unquoted_path.rstrip("/"))
            return filename or "downloaded_file.bin"
        if self.local_path is not None:
            return self.local_path.name
        return "output.bin"

    def _build_info(self) -> CloudSourceInfo:
        items: List[CloudItemInfo] = []
        security_patch = ""
        metadata_text = self._read_zip_metadata_text() if self.zip_file is not None else ""

        if self.mode in ("payload", "zip_payload") and self.manifest is not None:
            security_patch = self.manifest.security_patch_level
            for idx, partition in enumerate(self.manifest.partitions, 1):
                items.append(
                    CloudItemInfo(
                        index=idx,
                        name=f"{partition.name}.img",
                        output_filename=f"{partition.name}.img",
                        orig_size=partition.size_bytes,
                        comp_size=partition.compressed_bytes,
                        kind="payload_part",
                        payload_part=partition,
                    )
                )
        elif self.mode == "zip" and self.zip_file is not None:
            zip_entries = [entry for entry in self.zip_file.infolist() if not entry.is_dir()]
            for idx, entry in enumerate(zip_entries, 1):
                items.append(
                    CloudItemInfo(
                        index=idx,
                        name=entry.filename,
                        output_filename=os.path.basename(entry.filename),
                        orig_size=entry.file_size,
                        comp_size=entry.compress_size,
                        kind="zip_entry",
                        zip_member=entry.filename,
                    )
                )
        else:
            direct_filename = self._guess_direct_filename()
            items.append(
                CloudItemInfo(
                    index=1,
                    name=direct_filename,
                    output_filename=direct_filename,
                    orig_size=self.total_size,
                    comp_size=self.total_size,
                    kind="direct",
                )
            )

        metadata_downloaded_bytes = self.http_client.total_downloaded if self.http_client is not None else 0
        return CloudSourceInfo(
            source=self.source,
            is_url=self.is_url,
            mode=self.mode,
            total_size=self.total_size,
            security_patch=security_patch,
            metadata_text=metadata_text,
            metadata_Read_bytes=metadata_downloaded_bytes,
            items=items,
        )

    def close(self) -> None:
        if self.zip_file is not None:
            try:
                self.zip_file.close()
            except Exception:
                pass
            self.zip_file = None
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        if self.http_client is not None:
            self.http_client.close()
