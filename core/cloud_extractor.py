"""Cloud & HTTP-Range ROM / ZIP / OTA payload.bin inspection, extraction, and Xiaomi ROM lookup.

Features:
- Zero-external-dependency HTTP Range (206 Partial Content) virtual reader with 128 KB block cache,
  persistent per-thread HTTP/HTTPS keep-alive connections, automatic retry, and Xiaomi CDN mirror failover.
- Pure-Python Android OTA CrAU v2 (DeltaArchiveManifest) Protobuf wire-format parser & parallel
  partition extractor (REPLACE, REPLACE_XZ, REPLACE_BZ, ZERO/DISCARD, optional ZSTD) with SHA-256 verification.
- Remote & local standard .zip central-directory inspection and streaming member extraction.
- Multi-source Xiaomi Recovery ROM lookup by codename or model keyword (parallel hyperos.fans JSON
  API + xiaomirom.com /series/<code/> regional scraping + XiaomiFirmwareUpdater fallback) with
  filename deduplication and canonical region normalization.
- Non-blocking PySide6 QThread workers for lookup, source inspection, and cancellable parallel extraction.
"""

from __future__ import annotations

import bz2
import concurrent.futures
import hashlib
import http.client
import io
import json
import lzma
import os
import re
import shutil
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QThread, Signal

from core.models import format_bytes

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

ROM_MIRRORS: Tuple[str, ...] = (
    "https://bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com",
    "https://cdnorg.d.miui.com",
    "https://bn.d.miui.com",
)

HYPEROS_FANS_DEVICE_URL = "https://data.hyperos.fans/devices/{codename}.json"
HYPEROS_FANS_INDEX_URL = "https://data.hyperos.fans/devices.json"

CANONICAL_REGIONS: Tuple[str, ...] = (
    "China",
    "Global",
    "EEA",
    "Taiwan",
    "India",
    "Indonesia",
    "Russia",
    "Turkey",
    "Japan",
)
_REGION_ORDER: Dict[str, int] = {reg: idx for idx, reg in enumerate(CANONICAL_REGIONS)}


# ============================================================================
# 1. HTTP RANGE VIRTUAL READER WITH BLOCK CACHE & MULTI-CDN FAILOVER
# ============================================================================


class HttpRangeClient:
    """Thread-safe HTTP/HTTPS Range client with 128 KB LRU block cache and keep-alive pooling."""

    BLOCK_SIZE = 128 * 1024
    MAX_CACHE_BLOCKS = 64

    def __init__(self, url: str, timeout: float = 25.0) -> None:
        self.original_url = url.strip()
        self.timeout = timeout
        self.ssl_ctx = ssl.create_default_context()
        self.final_url, self.size = self._probe_url(self.original_url)
        self.parsed = urllib.parse.urlsplit(self.final_url)
        self._tls = threading.local()
        self._cache: Dict[int, bytes] = {}
        self._cache_order: List[int] = []
        self._cache_lock = threading.Lock()
        self.total_downloaded = 0
        self._stat_lock = threading.Lock()

    @staticmethod
    def _candidate_mirror_urls(url: str) -> List[str]:
        candidates = [url]
        for mirror in ROM_MIRRORS:
            if url.startswith(mirror + "/"):
                tail = url[len(mirror) :]
                for alt in ROM_MIRRORS:
                    if alt != mirror:
                        candidates.append(alt + tail)
                break
        return candidates

    def _probe_url(self, url: str) -> Tuple[str, int]:
        last_exc: Optional[Exception] = None
        for cand in self._candidate_mirror_urls(url):
            req = urllib.request.Request(
                cand,
                headers={
                    "User-Agent": USER_AGENT,
                    "Range": "bytes=0-0",
                    "Accept-Encoding": "identity",
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self.ssl_ctx) as resp:
                    final_url = resp.geturl()
                    status = resp.status
                    content_range = resp.headers.get("Content-Range", "")
                    content_len = resp.headers.get("Content-Length", "")
                    accept_ranges = resp.headers.get("Accept-Ranges", "").lower()

                    if status == 206 and "/" in content_range:
                        total_str = content_range.rsplit("/", 1)[-1].strip()
                        if total_str.isdigit():
                            return final_url, int(total_str)

                    if status == 200:
                        raise ValueError(
                            "Remote server did not return 206 Partial Content (HTTP Range unsupported or HTML page link)."
                        )

                    if accept_ranges == "none":
                        raise ValueError("Remote server rejected HTTP Range requests (Accept-Ranges: none).")

                    if content_len.isdigit():
                        return final_url, int(content_len)
            except urllib.error.HTTPError as e:
                last_exc = RuntimeError(f"HTTP {e.code}: {e.reason}")
            except urllib.error.URLError as e:
                last_exc = RuntimeError(f"Network error: {e.reason}")
            except Exception as e:
                last_exc = e

        if last_exc is not None:
            raise last_exc
        raise ValueError("Unable to determine remote file size (missing Content-Range / Content-Length).")

    def _get_conn(self) -> http.client.HTTPConnection:
        conn = getattr(self._tls, "conn", None)
        if conn is not None:
            return conn
        host = self.parsed.hostname
        port = self.parsed.port
        if self.parsed.scheme.lower() == "https":
            conn = http.client.HTTPSConnection(
                host, port or 443, timeout=self.timeout, context=self.ssl_ctx
            )
        else:
            conn = http.client.HTTPConnection(host, port or 80, timeout=self.timeout)
        self._tls.conn = conn
        return conn

    def _reset_conn(self) -> None:
        conn = getattr(self._tls, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._tls.conn = None

    def fetch_range(
        self,
        start: int,
        length: int,
        progress_cb: Optional[Callable[[int], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> bytes:
        if length <= 0 or start >= self.size:
            return b""
        end = min(start + length - 1, self.size - 1)
        expected = end - start + 1

        path = self.parsed.path or "/"
        if self.parsed.query:
            path = f"{path}?{self.parsed.query}"

        last_err: Optional[Exception] = None
        for attempt in range(4):
            if cancel_check and cancel_check():
                raise InterruptedError("Cancelled")
            got_this_attempt = 0
            try:
                conn = self._get_conn()
                headers = {
                    "User-Agent": USER_AGENT,
                    "Range": f"bytes={start}-{end}",
                    "Accept-Encoding": "identity",
                    "Connection": "keep-alive",
                }
                conn.request("GET", path, headers=headers)
                resp = conn.getresponse()

                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    resp.read()
                    if loc:
                        self.final_url = urllib.parse.urljoin(self.final_url, loc)
                        self.parsed = urllib.parse.urlsplit(self.final_url)
                        path = self.parsed.path or "/"
                        if self.parsed.query:
                            path = f"{path}?{self.parsed.query}"
                        self._reset_conn()
                        continue

                if resp.status != 206:
                    resp.read()
                    raise RuntimeError(f"Expected HTTP 206 Partial Content, got {resp.status}.")

                chunks = bytearray()
                while len(chunks) < expected:
                    if cancel_check and cancel_check():
                        self._reset_conn()
                        raise InterruptedError("Cancelled")
                    chunk = resp.read(min(65536, expected - len(chunks)))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                    n = len(chunk)
                    got_this_attempt += n
                    with self._stat_lock:
                        self.total_downloaded += n
                    if progress_cb:
                        progress_cb(n)

                if len(chunks) != expected:
                    raise IOError(f"Incomplete HTTP Range read ({len(chunks)}/{expected} bytes).")
                return bytes(chunks)

            except InterruptedError:
                raise
            except Exception as exc:
                if progress_cb and got_this_attempt:
                    progress_cb(-got_this_attempt)
                last_err = exc
                self._reset_conn()
                if attempt < 3:
                    time.sleep(0.4 * (attempt + 1))

        raise RuntimeError(f"HTTP Range download failed at offset {start}: {last_err}")

    def read_cached(self, start: int, length: int) -> bytes:
        if length <= 0 or start >= self.size:
            return b""
        length = min(length, self.size - start)
        if length > self.BLOCK_SIZE * 2:
            return self.fetch_range(start, length)

        out = bytearray()
        pos = start
        remain = length
        while remain > 0:
            blk_idx = pos // self.BLOCK_SIZE
            blk_off = pos % self.BLOCK_SIZE
            blk_data = self._get_block(blk_idx)
            take = min(remain, len(blk_data) - blk_off)
            if take <= 0:
                break
            out.extend(blk_data[blk_off : blk_off + take])
            pos += take
            remain -= take
        return bytes(out)

    def _get_block(self, blk_idx: int) -> bytes:
        with self._cache_lock:
            if blk_idx in self._cache:
                return self._cache[blk_idx]
        blk_start = blk_idx * self.BLOCK_SIZE
        data = self.fetch_range(blk_start, self.BLOCK_SIZE)
        with self._cache_lock:
            if blk_idx not in self._cache:
                if len(self._cache_order) >= self.MAX_CACHE_BLOCKS:
                    evict = self._cache_order.pop(0)
                    self._cache.pop(evict, None)
                self._cache[blk_idx] = data
                self._cache_order.append(blk_idx)
        return data

    def close(self) -> None:
        self._reset_conn()


class HttpFileView(io.RawIOBase):
    """Seekable RawIOBase over HttpRangeClient compatible with Python's zipfile.ZipFile."""

    def __init__(self, client: HttpRangeClient, base_offset: int = 0, sub_size: Optional[int] = None) -> None:
        super().__init__()
        self.client = client
        self.base_offset = base_offset
        self.size = (client.size - base_offset) if sub_size is None else sub_size
        self.pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_SET:
            new_pos = offset
        elif whence == os.SEEK_CUR:
            new_pos = self.pos + offset
        elif whence == os.SEEK_END:
            new_pos = self.size + offset
        else:
            raise io.UnsupportedOperation(f"Unsupported seek whence: {whence}")
        self.pos = max(0, min(new_pos, self.size))
        return self.pos

    def readinto(self, b: bytearray | memoryview) -> int:
        if self.pos >= self.size:
            return 0
        to_read = min(len(b), self.size - self.pos)
        data = self.client.read_cached(self.base_offset + self.pos, to_read)
        n = len(data)
        b[:n] = data
        self.pos += n
        return n


# ============================================================================
# 2. ANDROID OTA PAYLOAD.BIN (CrAU v2 / DeltaArchiveManifest) WIRE DECODER
# ============================================================================

OP_REPLACE = 0
OP_REPLACE_BZ = 1
OP_SOURCE_COPY = 4
OP_SOURCE_BSDIFF = 5
OP_ZERO = 6
OP_DISCARD = 7
OP_REPLACE_XZ = 8
OP_REPLACE_ZSTD = 14


@dataclass
class Extent:
    start_block: int = 0
    num_blocks: int = 0


@dataclass
class InstallOp:
    op_type: int = 0
    data_offset: int = 0
    data_length: int = 0
    dst_extents: List[Extent] = field(default_factory=list)
    data_sha256_hash: bytes = b""


@dataclass
class PayloadPartition:
    name: str = ""
    size_bytes: int = 0
    sha256_hash: bytes = b""
    operations: List[InstallOp] = field(default_factory=list)

    @property
    def compressed_bytes(self) -> int:
        return sum(op.data_length for op in self.operations)


@dataclass
class PayloadManifest:
    block_size: int = 4096
    minor_version: int = 0
    security_patch_level: str = ""
    partitions: List[PayloadPartition] = field(default_factory=list)


def _read_varint(buf: memoryview, pos: int) -> Tuple[int, int]:
    result = 0
    shift = 0
    n = len(buf)
    while pos < n:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
    raise ValueError("Truncated Protobuf varint in OTA manifest.")


def _iter_pb_fields(data: bytes | memoryview):
    mv = data if isinstance(data, memoryview) else memoryview(data)
    pos = 0
    end = len(mv)
    while pos < end:
        tag, pos = _read_varint(mv, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:
            val, pos = _read_varint(mv, pos)
            yield field_num, wire_type, val
        elif wire_type == 1:
            yield field_num, wire_type, mv[pos : pos + 8]
            pos += 8
        elif wire_type == 2:
            length, pos = _read_varint(mv, pos)
            yield field_num, wire_type, mv[pos : pos + length]
            pos += length
        elif wire_type == 5:
            yield field_num, wire_type, mv[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"Unsupported Protobuf wire type: {wire_type}")


def _parse_extent(buf: memoryview) -> Extent:
    ext = Extent()
    for fnum, _, val in _iter_pb_fields(buf):
        if fnum == 1:
            ext.start_block = int(val)
        elif fnum == 2:
            ext.num_blocks = int(val)
    return ext


def _parse_install_op(buf: memoryview) -> InstallOp:
    op = InstallOp()
    for fnum, _, val in _iter_pb_fields(buf):
        if fnum == 1:
            op.op_type = int(val)
        elif fnum == 2:
            op.data_offset = int(val)
        elif fnum == 3:
            op.data_length = int(val)
        elif fnum == 6:
            op.dst_extents.append(_parse_extent(val))
        elif fnum == 8:
            op.data_sha256_hash = bytes(val)
    return op


def _parse_partition_update(buf: memoryview, block_size: int) -> PayloadPartition:
    part = PayloadPartition()
    for fnum, _, val in _iter_pb_fields(buf):
        if fnum == 1:
            part.name = bytes(val).decode("utf-8", errors="replace")
        elif fnum == 7:
            for pf, _, pval in _iter_pb_fields(val):
                if pf == 1:
                    part.size_bytes = int(pval)
                elif pf == 2:
                    part.sha256_hash = bytes(pval)
        elif fnum == 8:
            part.operations.append(_parse_install_op(val))
    if part.size_bytes == 0 and part.operations:
        max_blocks = 0
        for op in part.operations:
            for ext in op.dst_extents:
                max_blocks = max(max_blocks, ext.start_block + ext.num_blocks)
        part.size_bytes = max_blocks * block_size
    return part


def parse_payload_manifest(raw_manifest: bytes) -> PayloadManifest:
    manifest = PayloadManifest()
    raw_parts: List[bytes] = []
    for fnum, _, val in _iter_pb_fields(raw_manifest):
        if fnum == 3:
            manifest.block_size = int(val)
        elif fnum == 12:
            manifest.minor_version = int(val)
        elif fnum == 13:
            raw_parts.append(bytes(val))
        elif fnum == 18:
            manifest.security_patch_level = bytes(val).decode("utf-8", errors="replace")
    for rp in raw_parts:
        manifest.partitions.append(_parse_partition_update(memoryview(rp), manifest.block_size))
    return manifest


def decompress_ota_op(op: InstallOp, raw_data: bytes) -> bytes:
    if op.data_sha256_hash:
        if hashlib.sha256(raw_data).digest() != op.data_sha256_hash:
            raise ValueError("SHA-256 mismatch on downloaded OTA operation chunk.")
    if op.op_type == OP_REPLACE:
        return raw_data
    if op.op_type == OP_REPLACE_XZ:
        return lzma.decompress(raw_data)
    if op.op_type == OP_REPLACE_BZ:
        return bz2.decompress(raw_data)
    if op.op_type in (OP_ZERO, OP_DISCARD):
        return b""
    if op.op_type == OP_REPLACE_ZSTD:
        try:
            import zstandard as zstd  # type: ignore
            return zstd.ZstdDecompressor().decompress(raw_data)
        except ImportError as exc:
            raise RuntimeError("ZSTD payload compression requires 'zstandard' package.") from exc
    if op.op_type in (OP_SOURCE_COPY, OP_SOURCE_BSDIFF):
        raise RuntimeError("Incremental/Differential OTA operation cannot be extracted without source image.")
    raise RuntimeError(f"Unsupported OTA InstallOperation type: {op.op_type}")


# ============================================================================
# 3. UNIFIED CLOUD / LOCAL ARCHIVE SESSION
# ============================================================================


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
    metadata_Read_bytes: int = 0
    items: List[CloudItemInfo] = field(default_factory=list)


def get_zip_member_raw_offset(stream: io.IOBase, zinfo: zipfile.ZipInfo) -> int:
    stream.seek(zinfo.header_offset)
    local_hdr = stream.read(30)
    if len(local_hdr) < 30 or local_hdr[:4] != b"PK\x03\x04":
        raise ValueError("Invalid ZIP local file header.")
    fname_len, extra_len = struct.unpack("<HH", local_hdr[26:30])
    return zinfo.header_offset + 30 + fname_len + extra_len


class CloudSession:
    """Manages an open HTTP-Range or local file session for inspection and extraction."""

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
        if self.is_url:
            self.http_client = HttpRangeClient(self.source)
            self.total_size = self.http_client.size
            self.stream = io.BufferedReader(HttpFileView(self.http_client), buffer_size=131072)
        else:
            p = Path(self.source)
            if not p.is_file():
                raise FileNotFoundError(f"File not found: {self.source}")
            self.local_path = p
            self.total_size = p.stat().st_size
            self.stream = open(p, "rb")

        self.stream.seek(0)
        magic = self.stream.read(4)
        if magic == b"CrAU":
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

        names = self.zip_file.namelist()
        payload_candidates = [n for n in names if n == "payload.bin" or n.endswith("/payload.bin")]
        if payload_candidates:
            zinfo = self.zip_file.getinfo(payload_candidates[0])
            if zinfo.compress_type == zipfile.ZIP_STORED:
                self.mode = "zip_payload"
                self.payload_base_offset = get_zip_member_raw_offset(self.stream, zinfo)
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
        if self.is_url and self.http_client is not None:
            return self.http_client.fetch_range(
                abs_offset, length, progress_cb=progress_cb, cancel_check=cancel_check
            )
        assert self.local_path is not None
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")
        with open(self.local_path, "rb") as lf:
            lf.seek(abs_offset)
            data = lf.read(length)
        if progress_cb and data:
            progress_cb(len(data))
        return data

    def _load_payload_header(self, base_offset: int) -> Tuple[int, PayloadManifest]:
        hdr = self.read_slice(base_offset, 24)
        if len(hdr) < 20 or hdr[:4] != b"CrAU":
            raise ValueError("Invalid Android OTA payload.bin header (missing CrAU magic).")
        version = struct.unpack(">Q", hdr[4:12])[0]
        manifest_size = struct.unpack(">Q", hdr[12:20])[0]
        if version == 1:
            meta_sig_size = 0
            manifest_off = 20
        elif version >= 2:
            meta_sig_size = struct.unpack(">I", hdr[20:24])[0]
            manifest_off = 24
        else:
            raise ValueError(f"Unsupported payload.bin version: {version}")

        raw_manifest = self.read_slice(base_offset + manifest_off, manifest_size)
        blob_offset = base_offset + manifest_off + manifest_size + meta_sig_size
        return blob_offset, parse_payload_manifest(raw_manifest)

    def _read_zip_metadata_text(self) -> str:
        if self.zip_file is None:
            return ""
        chunks: List[str] = []
        for name in self.zip_file.namelist():
            if name.endswith("META-INF/com/android/metadata") or name.endswith("payload_properties.txt"):
                try:
                    raw = self.zip_file.read(name).decode("utf-8", errors="replace").strip()
                    if raw:
                        chunks.append(f"[{name}]\n{raw}")
                except Exception:
                    pass
        return "\n\n".join(chunks)

    def _guess_direct_filename(self) -> str:
        if self.is_url and self.http_client is not None:
            path_part = urllib.parse.unquote(self.http_client.parsed.path)
            name = os.path.basename(path_part.rstrip("/"))
            return name or "downloaded_file.bin"
        if self.local_path is not None:
            return self.local_path.name
        return "output.bin"

    def _build_info(self) -> CloudSourceInfo:
        items: List[CloudItemInfo] = []
        sec_patch = ""
        meta_txt = self._read_zip_metadata_text() if self.zip_file is not None else ""

        if self.mode in ("payload", "zip_payload") and self.manifest is not None:
            sec_patch = self.manifest.security_patch_level
            for idx, part in enumerate(self.manifest.partitions, 1):
                items.append(
                    CloudItemInfo(
                        index=idx,
                        name=f"{part.name}.img",
                        output_filename=f"{part.name}.img",
                        orig_size=part.size_bytes,
                        comp_size=part.compressed_bytes,
                        kind="payload_part",
                        payload_part=part,
                    )
                )
        elif self.mode == "zip" and self.zip_file is not None:
            entries = [zi for zi in self.zip_file.infolist() if not zi.is_dir()]
            for idx, zi in enumerate(entries, 1):
                items.append(
                    CloudItemInfo(
                        index=idx,
                        name=zi.filename,
                        output_filename=os.path.basename(zi.filename),
                        orig_size=zi.file_size,
                        comp_size=zi.compress_size,
                        kind="zip_entry",
                        zip_member=zi.filename,
                    )
                )
        else:
            fname = self._guess_direct_filename()
            items.append(
                CloudItemInfo(
                    index=1,
                    name=fname,
                    output_filename=fname,
                    orig_size=self.total_size,
                    comp_size=self.total_size,
                    kind="direct",
                )
            )

        meta_dl = self.http_client.total_downloaded if self.http_client is not None else 0
        return CloudSourceInfo(
            source=self.source,
            is_url=self.is_url,
            mode=self.mode,
            total_size=self.total_size,
            security_patch=sec_patch,
            metadata_text=meta_txt,
            metadata_Read_bytes=meta_dl,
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


# ============================================================================
# 4. MULTI-SOURCE XIAOMI RECOVERY ROM LOOKUP (BY CODENAME / KEYWORD)
# ============================================================================


@dataclass
class RomLookupEntry:
    region: str
    version: str
    android_ver: str
    filename: str
    url: str
    source: str = ""


def _http_get_text(url: str, timeout: float = 12.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read().decode("utf-8", errors="replace")


def normalize_region_label(raw: str) -> str:
    """Normalize region codes, slugs, or branch names into canonical Xiaomi region labels."""
    s = (raw or "").strip().lower()
    if not s:
        return "Global"

    exact_map = {
        "cn": "China",
        "china": "China",
        "zh": "China",
        "global": "Global",
        "mi": "Global",
        "intl": "Global",
        "eea": "EEA",
        "eu": "EEA",
        "europe": "EEA",
        "tw": "Taiwan",
        "taiwan": "Taiwan",
        "in": "India",
        "india": "India",
        "id": "Indonesia",
        "indonesia": "Indonesia",
        "ru": "Russia",
        "russia": "Russia",
        "tr": "Turkey",
        "turkey": "Turkey",
        "jp": "Japan",
        "japan": "Japan",
        "kr": "Korea",
        "korea": "Korea",
        "lm": "Latin America",
        "mx": "Mexico",
    }
    if s in exact_map:
        return exact_map[s]

    tokens = [tok for tok in re.split(r"[^a-z0-9]+", s) if tok]
    token_set = set(tokens)
    # Check specific regional keywords BEFORE "global" (e.g. songyuan_eea_global -> EEA)
    for key, label in (
        ("china", "China"),
        ("eea", "EEA"),
        ("europe", "EEA"),
        ("taiwan", "Taiwan"),
        ("india", "India"),
        ("indonesia", "Indonesia"),
        ("russia", "Russia"),
        ("turkey", "Turkey"),
        ("japan", "Japan"),
        ("korea", "Korea"),
    ):
        if key in token_set:
            return label

    # Match 2-letter regional tokens inside underscore/hyphen branch codes (e.g. songyuan_tw_global)
    for code, label in (
        ("cn", "China"),
        ("eu", "EEA"),
        ("tw", "Taiwan"),
        ("in", "India"),
        ("id", "Indonesia"),
        ("ru", "Russia"),
        ("tr", "Turkey"),
        ("jp", "Japan"),
        ("kr", "Korea"),
    ):
        if f"_{code}_" in f"_{s}_" or f"-{code}-" in f"-{s}-":
            return label

    if "global" in token_set:
        return "Global"
    return "Global"


def _detect_region_label(slug: str) -> str:
    return normalize_region_label(slug)


def _version_sort_key(version: str) -> Tuple[int, Tuple[int, ...], str]:
    """Return a sortable key ranking newer HyperOS/MIUI version strings higher."""
    v = (version or "").strip()
    upper = v.upper()
    tier = 2 if upper.startswith("OS") else (1 if upper.startswith("V") else 0)
    m = re.search(r"(\d+(?:\.\d+)*)", v)
    nums = tuple(int(p) for p in m.group(1).split(".")) if m else ()
    return (tier, nums, v)


def _is_secondary_rom_entry(entry: RomLookupEntry) -> bool:
    fn = entry.filename.lower()
    ver = entry.version.lower()
    return ("_demo" in fn) or ("demo-" in fn) or (".ep." in ver) or ("epstdee" in fn)


def parse_rom_zip_metadata(zname: str) -> Optional[Tuple[str, str]]:
    """Extract (version, android_version) from a Xiaomi Recovery ROM .zip filename."""
    m_os = re.search(r"-ota_full-([A-Za-z0-9.]+)-user-([0-9.]+)-[0-9a-fA-F]{8,16}\.zip$", zname)
    if m_os:
        return m_os.group(1), m_os.group(2)
    parts = zname[:-4].split("_") if zname.lower().endswith(".zip") else []
    if "_pre_" in zname and len(parts) >= 6:
        return parts[3], parts[-1]
    if len(parts) >= 5:
        return parts[2], parts[-1]
    return None


def parse_xiaomirom_series_links(html: str, filter_token: str = "") -> List[str]:
    """Extract /rom/... regional URLs from xiaomirom.com HTML (supports both quoted and unquoted href/nav)."""
    link_re = re.compile(
        r'(?:href|nav)=["\']?((?:https?://xiaomirom\.com)?/rom/[^\s"\'<>]+)',
        re.IGNORECASE,
    )
    pages: List[str] = []
    tok = filter_token.strip().lower()
    tok_slug = re.sub(r"[\s_]+", "-", tok) if tok else ""
    base_code = tok.split("_")[0] if tok else ""

    for m in link_re.finditer(html):
        href = m.group(1)
        if href.startswith("/"):
            href = "https://xiaomirom.com" + href
        if tok:
            slug = href.rstrip("/").rsplit("/", 1)[-1].lower()
            if f"-{base_code}-" not in f"-{slug}-" and tok_slug not in slug:
                continue
        if href not in pages:
            pages.append(href)
    return pages


def parse_xiaomirom_region_zips(page_html: str, region: str, max_per_region: int = 8) -> List[RomLookupEntry]:
    """Extract Recovery .zip entries from a single xiaomirom.com regional ROM page."""
    zip_re = re.compile(
        r'([A-Za-z0-9._-]+(?:-ota_full-[A-Za-z0-9._-]+-user-[0-9.]+-[0-9a-fA-F]{8,16}|_[A-Za-z0-9._-]+_[0-9a-fA-F]{10}_[0-9.]+)\.zip)'
    )
    norm_region = normalize_region_label(region)
    entries: List[RomLookupEntry] = []
    seen = set()
    for zm in zip_re.finditer(page_html):
        zname = zm.group(1)
        if zname in seen:
            continue
        seen.add(zname)
        parsed = parse_rom_zip_metadata(zname)
        if not parsed:
            continue
        ver, and_ver = parsed
        entries.append(
            RomLookupEntry(
                region=norm_region,
                version=ver,
                android_ver=and_ver,
                filename=zname,
                url=f"{ROM_MIRRORS[0]}/{ver}/{zname}",
                source="xiaomirom.com",
            )
        )
        if len(entries) >= max_per_region:
            break
    return entries


def parse_hyperos_fans_index(index_data: object, query: str, max_matches: int = 3) -> List[str]:
    """Resolve a codename or model keyword against data.hyperos.fans/devices.json."""
    if not isinstance(index_data, dict):
        return []
    raw_q = query.strip().lower()
    if not raw_q:
        return []
    tokens = [tok for tok in re.split(r"[\s/_-]+", raw_q) if tok]
    if not tokens:
        return []

    exact: List[str] = []
    partial: List[str] = []
    seen = set()

    for brand_block in index_data.values():
        if not isinstance(brand_block, dict):
            continue
        devices = brand_block.get("devices")
        if not isinstance(devices, list):
            continue
        for dev in devices:
            if not isinstance(dev, dict):
                continue
            code = str(dev.get("code") or "").strip().lower()
            if not code or code in seen:
                continue
            name_obj = dev.get("name") or {}
            series_obj = dev.get("series") or {}
            name_en = str(name_obj.get("en") or "").lower() if isinstance(name_obj, dict) else str(name_obj).lower()
            name_zh = str(name_obj.get("zh") or "").lower() if isinstance(name_obj, dict) else ""
            series_en = str(series_obj.get("en") or "").lower() if isinstance(series_obj, dict) else ""
            haystack = f"{code} {name_en} {name_zh} {series_en}"

            if code == raw_q or code == raw_q.split("_")[0]:
                seen.add(code)
                exact.append(code)
            elif all(tok in haystack for tok in tokens):
                seen.add(code)
                partial.append(code)

    return (exact + partial)[:max_matches]


def parse_hyperos_fans_device_json(data: object, max_per_region: int = 12) -> List[RomLookupEntry]:
    """Parse Recovery ROM .zip entries from a data.hyperos.fans/devices/<codename>.json payload."""
    if not isinstance(data, dict):
        return []
    branches = data.get("branches")
    if not isinstance(branches, list):
        return []

    by_region: Dict[str, List[Tuple[int, RomLookupEntry]]] = {}
    seen_files = set()

    for branch in branches:
        if not isinstance(branch, dict):
            continue
        raw_reg = str(branch.get("region") or "").strip()
        branch_code = str(branch.get("branchCode") or "").strip()
        name_obj = branch.get("name")
        branch_name_en = (
            str(name_obj.get("en") or "").strip()
            if isinstance(name_obj, dict)
            else str(name_obj or "").strip()
        )
        region = normalize_region_label(raw_reg or branch_code or branch_name_en)

        ep_flag = int(branch.get("ep") or 0) if str(branch.get("ep") or "0").isdigit() else 0
        idtag = str(branch.get("idtag") or "").strip().upper()
        bcode_l = branch_code.lower()
        bname_l = branch_name_en.lower()
        is_demo_or_ep = (
            ep_flag != 0
            or "demo" in bcode_l
            or "demo" in bname_l
            or "enterprise" in bname_l
            or idtag in {"CNOD", "EPSTD"}
            or idtag.startswith("EP")
        )
        branch_prio = 1 if is_demo_or_ep else 0

        roms = branch.get("roms")
        if not isinstance(roms, dict):
            continue
        for ver_key, rom_info in roms.items():
            if not isinstance(rom_info, dict):
                continue
            rec = str(rom_info.get("recovery") or "").strip()
            if not rec or not rec.lower().endswith(".zip"):
                continue

            if rec.lower().startswith(("http://", "https://")):
                url = rec
                filename = urllib.parse.urlsplit(rec).path.rsplit("/", 1)[-1]
            else:
                filename = rec.rsplit("/", 1)[-1]
                url = ""

            if not filename:
                continue
            fname_key = filename.lower()
            if fname_key in seen_files:
                continue

            parsed_meta = parse_rom_zip_metadata(filename)
            os_ver = str(rom_info.get("os") or "").strip()
            if not os_ver:
                os_ver = parsed_meta[0] if parsed_meta else str(ver_key or "").strip()
            if not os_ver:
                continue

            and_ver = str(rom_info.get("android") or "").strip()
            if not and_ver:
                and_ver = parsed_meta[1] if parsed_meta else "—"

            if not url:
                url = f"{ROM_MIRRORS[0]}/{os_ver}/{filename}"

            seen_files.add(fname_key)
            entry = RomLookupEntry(
                region=region,
                version=os_ver,
                android_ver=and_ver,
                filename=filename,
                url=url,
                source="hyperos.fans",
            )
            by_region.setdefault(region, []).append((branch_prio, entry))

    results: List[RomLookupEntry] = []
    for region in sorted(by_region.keys(), key=lambda r: (_REGION_ORDER.get(r, 99), r)):
        bucket = by_region[region]
        bucket.sort(key=lambda pair: _version_sort_key(pair[1].version), reverse=True)
        bucket.sort(key=lambda pair: pair[0])
        results.extend(entry for _, entry in bucket[:max_per_region])
    return results


def lookup_hyperos_fans_roms(query: str, max_per_region: int = 12) -> List[RomLookupEntry]:
    """Query hyperos.fans device JSON (direct codename first, devices.json keyword fallback)."""
    raw_q = query.strip().lower()
    if not raw_q:
        return []
    base_code = raw_q.split("_")[0]

    # 1. Direct codename JSON lookup (~25 KB, fast)
    for cand in dict.fromkeys([raw_q, base_code]):
        if not re.fullmatch(r"[a-z0-9-]+", cand):
            continue
        try:
            txt = _http_get_text(HYPEROS_FANS_DEVICE_URL.format(codename=cand), timeout=10.0)
            payload = json.loads(txt)
            entries = parse_hyperos_fans_device_json(payload, max_per_region=max_per_region)
            if entries:
                return entries
        except Exception:
            pass

    # 2. Keyword fallback via data.hyperos.fans/devices.json (e.g. "k100 pro max", "xiaomi 13")
    try:
        idx_txt = _http_get_text(HYPEROS_FANS_INDEX_URL, timeout=12.0)
        matched_codes = parse_hyperos_fans_index(json.loads(idx_txt), raw_q, max_matches=3)
    except Exception:
        return []

    if not matched_codes:
        return []

    def fetch_code(code: str) -> List[RomLookupEntry]:
        try:
            txt = _http_get_text(HYPEROS_FANS_DEVICE_URL.format(codename=code), timeout=10.0)
            return parse_hyperos_fans_device_json(json.loads(txt), max_per_region=max_per_region)
        except Exception:
            return []

    entries: List[RomLookupEntry] = []
    if len(matched_codes) == 1:
        entries.extend(fetch_code(matched_codes[0]))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(matched_codes)) as pool:
            for chunk in pool.map(fetch_code, matched_codes):
                entries.extend(chunk)
    return entries


def lookup_xiaomirom_roms(query: str) -> List[RomLookupEntry]:
    """Query xiaomirom.com /series/<code/> and regional ROM pages."""
    raw_q = query.strip().lower()
    if not raw_q:
        return []
    base_code = raw_q.split("_")[0]

    rom_pages: List[str] = []
    # 1. Direct /series/<codename>/ lookup (fast ~13 KB response)
    for cand in dict.fromkeys([raw_q, base_code]):
        if not re.fullmatch(r"[a-z0-9-]+", cand):
            continue
        try:
            direct_html = _http_get_text(f"https://xiaomirom.com/series/{cand}/", timeout=10.0)
            rom_pages = parse_xiaomirom_series_links(direct_html)
            if rom_pages:
                break
        except Exception:
            pass

    # 2. Fallback to full /series/ catalog search for model keywords (e.g. "k90", "poco f8")
    if not rom_pages:
        try:
            catalog_html = _http_get_text("https://xiaomirom.com/series/", timeout=15.0)
            rom_pages = parse_xiaomirom_series_links(catalog_html, filter_token=raw_q)
        except Exception:
            pass

    rom_pages.sort(
        key=lambda u: _REGION_ORDER.get(_detect_region_label(u.rstrip("/").rsplit("/", 1)[-1]), 99)
    )

    def fetch_one(url: str) -> List[RomLookupEntry]:
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        reg = _detect_region_label(slug)
        try:
            html = _http_get_text(url, timeout=12.0)
            return parse_xiaomirom_region_zips(html, reg)
        except Exception:
            return []

    results: List[RomLookupEntry] = []
    targets = rom_pages[:10]
    if targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            for chunk in pool.map(fetch_one, targets):
                results.extend(chunk)
    return results


def lookup_xfu_roms(query: str) -> List[RomLookupEntry]:
    """Fallback lookup against XiaomiFirmwareUpdater miui-updates-tracker latest.yml."""
    raw_q = query.strip().lower()
    if not raw_q:
        return []
    base_code = raw_q.split("_")[0]

    results: List[RomLookupEntry] = []
    try:
        yml_txt = _http_get_text(
            "https://raw.githubusercontent.com/XiaomiFirmwareUpdater/miui-updates-tracker/master/data/latest.yml",
            timeout=15.0,
        )
        for blk in yml_txt.split("\n- "):
            if f"codename: {base_code}" not in blk.lower():
                continue
            if "method: recovery" not in blk.lower():
                continue
            m_link = re.search(r"link:\s*(https?://\S+\.zip)", blk, re.IGNORECASE)
            if not m_link:
                continue
            furl = m_link.group(1).strip()
            zname = furl.rsplit("/", 1)[-1]
            parsed = parse_rom_zip_metadata(zname)
            ver, and_ver = parsed if parsed else ("Unknown", "—")
            reg = "China"
            m_name = re.search(r"name:\s*(.+)", blk)
            if m_name:
                nm = m_name.group(1).strip()
                if any(
                    kw in nm.lower()
                    for kw in ("eea", "europe", "global", "taiwan", "india", "indonesia", "russia", "turkey", "japan")
                ):
                    reg = normalize_region_label(nm)
            results.append(
                RomLookupEntry(
                    region=reg,
                    version=ver,
                    android_ver=and_ver,
                    filename=zname,
                    url=furl,
                    source="XiaomiFirmwareUpdater",
                )
            )
    except Exception:
        pass
    return results


def _entry_quality_score(entry: RomLookupEntry) -> Tuple[int, int, int, int, int]:
    """Score a RomLookupEntry so deduplication prefers valid CDN mirrors & richer metadata."""
    url_l = (entry.url or "").strip().lower()
    if any(url_l.startswith(m.lower() + "/") for m in ROM_MIRRORS):
        cdn_score = 3
    elif url_l.startswith("https://") and url_l.endswith(".zip"):
        cdn_score = 2
    elif url_l.startswith("http://") and url_l.endswith(".zip"):
        cdn_score = 1
    else:
        cdn_score = 0

    ver_ok = 1 if (entry.version and entry.version not in ("Unknown", "—")) else 0
    and_ok = 1 if (entry.android_ver and entry.android_ver not in ("Unknown", "—")) else 0
    reg_ok = 1 if entry.region in CANONICAL_REGIONS else 0
    src_prio = {"hyperos.fans": 3, "xiaomirom.com": 2, "XiaomiFirmwareUpdater": 1}.get(entry.source, 0)
    return (cdn_score, ver_ok + and_ok, reg_ok, ver_ok, src_prio)


def merge_rom_lookup_entries(entries: List[RomLookupEntry]) -> List[RomLookupEntry]:
    """Merge, normalize, deduplicate by filename, and sort ROM entries across sources."""
    dedup: Dict[str, RomLookupEntry] = {}
    for raw_entry in entries:
        fname = (raw_entry.filename or "").strip()
        if not fname:
            continue
        norm = RomLookupEntry(
            region=normalize_region_label(raw_entry.region),
            version=(raw_entry.version or "").strip() or "Unknown",
            android_ver=(raw_entry.android_ver or "").strip() or "—",
            filename=fname,
            url=(raw_entry.url or "").strip(),
            source=(raw_entry.source or "").strip(),
        )
        key = fname.lower()
        existing = dedup.get(key)
        if existing is None:
            dedup[key] = norm
            continue

        if _entry_quality_score(norm) > _entry_quality_score(existing):
            winner, loser = norm, existing
        else:
            winner, loser = existing, norm

        # Fill any missing metadata from the other source without losing the winning mirror/source
        if winner.version in ("", "Unknown", "—") and loser.version not in ("", "Unknown", "—"):
            winner.version = loser.version
        if winner.android_ver in ("", "Unknown", "—") and loser.android_ver not in ("", "Unknown", "—"):
            winner.android_ver = loser.android_ver
        if winner.region == "Global" and loser.region != "Global" and loser.region in CANONICAL_REGIONS:
            winner.region = loser.region
        if not winner.source and loser.source:
            winner.source = loser.source
        dedup[key] = winner

    merged = list(dedup.values())
    merged.sort(key=lambda e: _version_sort_key(e.version), reverse=True)
    merged.sort(key=lambda e: (_REGION_ORDER.get(e.region, 99), 1 if _is_secondary_rom_entry(e) else 0))
    return merged


def lookup_xiaomi_recovery_roms(query: str) -> List[RomLookupEntry]:
    """Lookup public Xiaomi Recovery ROM (.zip) CDN links from hyperos.fans + xiaomirom.com in parallel."""
    raw_q = query.strip().lower()
    if not raw_q:
        return []

    combined: List[RomLookupEntry] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fut_hof = pool.submit(lookup_hyperos_fans_roms, raw_q)
        fut_xrom = pool.submit(lookup_xiaomirom_roms, raw_q)
        for fut in (fut_hof, fut_xrom):
            try:
                combined.extend(fut.result())
            except Exception:
                pass

    merged = merge_rom_lookup_entries(combined)
    if merged:
        return merged

    # Fallback to XiaomiFirmwareUpdater GitHub tracker when both primary sources return nothing
    return merge_rom_lookup_entries(lookup_xfu_roms(raw_q))


# ============================================================================
# 5. PYSIDE6 BACKGROUND QTHREAD WORKERS
# ============================================================================


class RomLookupWorker(QThread):
    """Non-blocking background worker for Xiaomi Recovery ROM lookup."""

    finished_ok = Signal(list)   # List[RomLookupEntry]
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
    """Opens and inspects a remote HTTP-Range URL or local .zip / payload.bin off the UI thread."""

    finished_ok = Signal(object, object)  # (CloudSession, CloudSourceInfo)
    failed = Signal(str)

    def __init__(self, source: str, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.source = source

    def run(self) -> None:
        sess = CloudSession(self.source)
        try:
            info = sess.open()
            self.finished_ok.emit(sess, info)
        except Exception as exc:
            sess.close()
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


class CloudExtractWorker(QThread):
    """Parallel HTTP-Range / local partition & ZIP member extraction worker with clean cancellation."""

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
        self.workers = max(1, min(16, workers))
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        t0 = time.time()
        start_net = self.session.http_client.total_downloaded if self.session.http_client else 0
        total_target = sum(
            (it.comp_size if it.kind == "payload_part" else it.orig_size) for it in self.items
        )
        done_bytes = 0
        prog_lock = threading.Lock()
        last_emit = 0.0
        ok_count = 0
        saved_paths: List[Path] = []

        def on_bytes(delta: int, label: str) -> None:
            nonlocal done_bytes, last_emit
            with prog_lock:
                done_bytes = max(0, done_bytes + delta)
                now = time.time()
                if now - last_emit < 0.06 and done_bytes < total_target:
                    return
                last_emit = now
                pct = min(100.0, (done_bytes * 100.0 / total_target)) if total_target > 0 else 100.0
                spd = done_bytes / max(0.001, now - t0)
                self.progress_changed.emit(pct, spd, done_bytes, total_target, label)

        self.output_dir.mkdir(parents=True, exist_ok=True)

        for item in self.items:
            if self.is_cancelled():
                break
            self.item_status_changed.emit(item.index, "downloading", "")
            try:
                if item.kind == "payload_part" and item.payload_part is not None:
                    out_p, sha_ok = self._extract_payload_part(item.payload_part, on_bytes)
                    status_code = "done_sha_ok" if sha_ok is True else ("done_sha_warn" if sha_ok is False else "done")
                elif item.kind == "zip_entry" and item.zip_member is not None:
                    out_p = self._extract_zip_entry(item.zip_member, item.orig_size, on_bytes)
                    status_code = "done"
                else:
                    out_p = self._extract_direct(item.output_filename, on_bytes)
                    status_code = "done"

                saved_paths.append(out_p)
                ok_count += 1
                self.item_status_changed.emit(item.index, status_code, str(out_p))
                self.log_message.emit(
                    "OK",
                    f"{item.name} -> {out_p} ({format_bytes(item.orig_size)})",
                )
            except InterruptedError:
                self.item_status_changed.emit(item.index, "cancelled", "")
                break
            except Exception as exc:
                self.item_status_changed.emit(item.index, "error", str(exc))
                self.log_message.emit("ERROR", f"{item.name}: {exc}")

        elapsed = time.time() - t0
        used_net = (
            (self.session.http_client.total_downloaded - start_net)
            if self.session.http_client is not None
            else 0
        )
        self.finished_summary.emit(
            CloudExtractSummary(
                succeeded=ok_count,
                total=len(self.items),
                elapsed_sec=elapsed,
                downloaded_bytes=max(0, used_net),
                source_total_bytes=self.session.total_size,
                cancelled=self.is_cancelled(),
                output_dir=self.output_dir,
                extracted_paths=saved_paths,
            )
        )

    def _extract_payload_part(
        self,
        part: PayloadPartition,
        on_bytes: Callable[[int, str], None],
    ) -> Tuple[Path, Optional[bool]]:
        assert self.session.manifest is not None
        block_size = self.session.manifest.block_size
        out_path = self.output_dir / f"{part.name}.img"
        file_lock = threading.Lock()

        ops_sorted = sorted(
            [op for op in part.operations if op.op_type not in (OP_ZERO, OP_DISCARD) and op.data_length > 0],
            key=lambda o: o.data_offset,
        )

        batches: List[List[InstallOp]] = []
        cur_batch: List[InstallOp] = []
        cur_end = -1
        cur_bytes = 0
        max_batch = 4 * 1024 * 1024

        for op in ops_sorted:
            if cur_batch and op.data_offset == cur_end and (cur_bytes + op.data_length) <= max_batch:
                cur_batch.append(op)
                cur_end += op.data_length
                cur_bytes += op.data_length
            else:
                if cur_batch:
                    batches.append(cur_batch)
                cur_batch = [op]
                cur_end = op.data_offset + op.data_length
                cur_bytes = op.data_length
        if cur_batch:
            batches.append(cur_batch)

        label = f"{part.name}.img"
        try:
            with open(out_path, "wb") as out_f:
                if part.size_bytes > 0:
                    out_f.truncate(part.size_bytes)

                def run_batch(batch: List[InstallOp]) -> None:
                    if self.is_cancelled():
                        raise InterruptedError("Cancelled")
                    b_start = self.session.payload_blob_offset + batch[0].data_offset
                    b_len = sum(o.data_length for o in batch)
                    blob = self.session.read_slice(
                        b_start,
                        b_len,
                        progress_cb=lambda n: on_bytes(n, label),
                        cancel_check=self.is_cancelled,
                    )
                    cursor = 0
                    for op in batch:
                        if self.is_cancelled():
                            raise InterruptedError("Cancelled")
                        raw = blob[cursor : cursor + op.data_length]
                        cursor += op.data_length
                        plain = decompress_ota_op(op, raw)
                        p_off = 0
                        with file_lock:
                            for ext in op.dst_extents:
                                ext_bytes = ext.num_blocks * block_size
                                chunk = plain[p_off : p_off + ext_bytes]
                                out_f.seek(ext.start_block * block_size)
                                out_f.write(chunk)
                                p_off += ext_bytes

                eff_w = max(1, min(self.workers, len(batches) or 1))
                with concurrent.futures.ThreadPoolExecutor(max_workers=eff_w) as pool:
                    futures = [pool.submit(run_batch, b) for b in batches]
                    for fut in concurrent.futures.as_completed(futures):
                        fut.result()
        except InterruptedError:
            out_path.unlink(missing_ok=True)
            raise

        if part.sha256_hash:
            h = hashlib.sha256()
            with open(out_path, "rb") as vf:
                while True:
                    if self.is_cancelled():
                        out_path.unlink(missing_ok=True)
                        raise InterruptedError("Cancelled")
                    blk = vf.read(1024 * 1024)
                    if not blk:
                        break
                    h.update(blk)
            return out_path, (h.digest() == part.sha256_hash)
        return out_path, None

    def _extract_zip_entry(
        self,
        member_name: str,
        orig_size: int,
        on_bytes: Callable[[int, str], None],
    ) -> Path:
        assert self.session.zip_file is not None
        base_name = os.path.basename(member_name)
        out_path = self.output_dir / base_name
        if out_path.exists() and len(self.items) > 1:
            safe_rel = Path(*[p for p in Path(member_name).parts if p not in ("..", "/", "\\")])
            out_path = self.output_dir / safe_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)

        with self.session.zip_file.open(member_name, "r") as src, open(out_path, "wb") as dst:
            while True:
                if self.is_cancelled():
                    dst.close()
                    out_path.unlink(missing_ok=True)
                    raise InterruptedError("Cancelled")
                buf = src.read(65536)
                if not buf:
                    break
                dst.write(buf)
                on_bytes(len(buf), base_name)
        return out_path

    def _extract_direct(
        self,
        filename: str,
        on_bytes: Callable[[int, str], None],
    ) -> Path:
        out_path = self.output_dir / filename
        if self.session.is_url and self.session.http_client is not None:
            done = 0
            total = self.session.total_size
            with open(out_path, "wb") as dst:
                while done < total:
                    if self.is_cancelled():
                        dst.close()
                        out_path.unlink(missing_ok=True)
                        raise InterruptedError("Cancelled")
                    step = min(512 * 1024, total - done)
                    chunk = self.session.http_client.fetch_range(
                        done,
                        step,
                        progress_cb=lambda n: on_bytes(n, filename),
                        cancel_check=self.is_cancelled,
                    )
                    dst.write(chunk)
                    done += len(chunk)
        elif self.session.local_path is not None:
            shutil.copy2(self.session.local_path, out_path)
            on_bytes(self.session.total_size, filename)
        return out_path
