"""Trình đọc HTTP/HTTPS Range (206 Partial Content) có cache khối và tự đổi mirror CDN Xiaomi."""

from __future__ import annotations

import http.client
import io
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

ROM_MIRRORS: Tuple[str, ...] = (
    "https://bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com",
    "https://cdnorg.d.miui.com",
    "https://bn.d.miui.com",
)

DEFAULT_RANGE_TIMEOUT_SECONDS = 25.0
HTTP_RANGE_MAX_ATTEMPTS = 4
HTTP_RETRY_BASE_DELAY_SECONDS = 0.4
HTTP_READ_CHUNK_BYTES = 65_536
HTTP_STATUS_OK = 200
HTTP_STATUS_PARTIAL_CONTENT = 206
HTTP_REDIRECT_STATUS_CODES: Tuple[int, ...] = (301, 302, 303, 307, 308)
HTTP_DEFAULT_PORT = 80
HTTPS_DEFAULT_PORT = 443


class HttpRangeClient:
    """Client HTTP/HTTPS Range an toàn đa luồng với bộ nhớ đệm 128 KB và giữ kết nối keep-alive."""

    BLOCK_SIZE = 128 * 1024
    MAX_CACHE_BLOCKS = 64

    def __init__(self, url: str, timeout: float = DEFAULT_RANGE_TIMEOUT_SECONDS) -> None:
        self.original_url = url.strip()
        self.timeout = timeout
        self.ssl_ctx = ssl.create_default_context()
        self.final_url, self.size = self._probe_url(self.original_url)
        self.parsed = urllib.parse.urlsplit(self.final_url)
        # Mỗi luồng worker giữ riêng một kết nối HTTP keep-alive để tránh khóa lẫn nhau
        self._thread_local = threading.local()
        self._block_cache: Dict[int, bytes] = {}
        self._cache_order: List[int] = []
        self._cache_lock = threading.Lock()
        self.total_downloaded = 0
        self._stat_lock = threading.Lock()

    @staticmethod
    def _candidate_mirror_urls(url: str) -> List[str]:
        """Tạo danh sách URL dự phòng trên các mirror CDN chính thức của Xiaomi nếu khớp đầu đường dẫn."""
        candidates = [url]
        for mirror_root in ROM_MIRRORS:
            if url.startswith(mirror_root + "/"):
                relative_path = url[len(mirror_root) :]
                for alternate_mirror in ROM_MIRRORS:
                    if alternate_mirror != mirror_root:
                        candidates.append(alternate_mirror + relative_path)
                break
        return candidates

    def _probe_url(self, url: str) -> Tuple[str, int]:
        """Gửi yêu cầu Range 1 byte đầu tiên để xác minh server hỗ trợ 206 và lấy tổng dung lượng tệp."""
        last_error: Optional[Exception] = None
        for candidate_url in self._candidate_mirror_urls(url):
            request = urllib.request.Request(
                candidate_url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Range": "bytes=0-0",
                    "Accept-Encoding": "identity",
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout, context=self.ssl_ctx) as response:
                    final_url = response.geturl()
                    status_code = response.status
                    content_range = response.headers.get("Content-Range", "")
                    content_length = response.headers.get("Content-Length", "")
                    accept_ranges = response.headers.get("Accept-Ranges", "").lower()

                    if status_code == HTTP_STATUS_PARTIAL_CONTENT and "/" in content_range:
                        total_text = content_range.rsplit("/", 1)[-1].strip()
                        if total_text.isdigit():
                            return final_url, int(total_text)

                    if status_code == HTTP_STATUS_OK:
                        raise ValueError(
                            "Remote server did not return 206 Partial Content (HTTP Range unsupported or HTML page link)."
                        )

                    if accept_ranges == "none":
                        raise ValueError("Remote server rejected HTTP Range requests (Accept-Ranges: none).")

                    if content_length.isdigit():
                        return final_url, int(content_length)
            except urllib.error.HTTPError as exc:
                last_error = RuntimeError(f"HTTP {exc.code}: {exc.reason}")
            except urllib.error.URLError as exc:
                last_error = RuntimeError(f"Network error: {exc.reason}")
            except Exception as exc:
                last_error = exc

        if last_error is not None:
            raise last_error
        raise ValueError("Unable to determine remote file size (missing Content-Range / Content-Length).")

    def _get_connection(self) -> http.client.HTTPConnection:
        """Lấy hoặc mở mới kết nối HTTP/HTTPS gắn riêng với luồng hiện tại."""
        connection = getattr(self._thread_local, "conn", None)
        if connection is not None:
            return connection

        hostname = self.parsed.hostname
        port = self.parsed.port
        if self.parsed.scheme.lower() == "https":
            connection = http.client.HTTPSConnection(
                hostname,
                port or HTTPS_DEFAULT_PORT,
                timeout=self.timeout,
                context=self.ssl_ctx,
            )
        else:
            connection = http.client.HTTPConnection(
                hostname,
                port or HTTP_DEFAULT_PORT,
                timeout=self.timeout,
            )
        self._thread_local.conn = connection
        return connection

    def _reset_connection(self) -> None:
        """Đóng kết nối của luồng hiện tại để lần gọi sau mở lại kết nối sạch."""
        connection = getattr(self._thread_local, "conn", None)
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
            self._thread_local.conn = None

    def _build_request_path(self) -> str:
        path = self.parsed.path or "/"
        if self.parsed.query:
            return f"{path}?{self.parsed.query}"
        return path

    def fetch_range(
        self,
        start: int,
        length: int,
        progress_cb: Optional[Callable[[int], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> bytes:
        """Tải chính xác đoạn byte [start, start + length) qua HTTP 206, có thử lại khi đứt kết nối."""
        if length <= 0 or start >= self.size:
            return b""
        end = min(start + length - 1, self.size - 1)
        expected_bytes = end - start + 1
        request_path = self._build_request_path()

        last_error: Optional[Exception] = None
        for attempt in range(HTTP_RANGE_MAX_ATTEMPTS):
            if cancel_check and cancel_check():
                raise InterruptedError("Cancelled")
            downloaded_in_attempt = 0
            try:
                connection = self._get_connection()
                headers = {
                    "User-Agent": USER_AGENT,
                    "Range": f"bytes={start}-{end}",
                    "Accept-Encoding": "identity",
                    "Connection": "keep-alive",
                }
                connection.request("GET", request_path, headers=headers)
                response = connection.getresponse()

                if response.status in HTTP_REDIRECT_STATUS_CODES:
                    redirect_location = response.getheader("Location")
                    response.read()
                    if redirect_location:
                        self.final_url = urllib.parse.urljoin(self.final_url, redirect_location)
                        self.parsed = urllib.parse.urlsplit(self.final_url)
                        request_path = self._build_request_path()
                        self._reset_connection()
                        continue

                if response.status != HTTP_STATUS_PARTIAL_CONTENT:
                    response.read()
                    raise RuntimeError(f"Expected HTTP 206 Partial Content, got {response.status}.")

                buffer = bytearray()
                while len(buffer) < expected_bytes:
                    if cancel_check and cancel_check():
                        self._reset_connection()
                        raise InterruptedError("Cancelled")
                    chunk = response.read(min(HTTP_READ_CHUNK_BYTES, expected_bytes - len(buffer)))
                    if not chunk:
                        break
                    buffer.extend(chunk)
                    chunk_len = len(chunk)
                    downloaded_in_attempt += chunk_len
                    with self._stat_lock:
                        self.total_downloaded += chunk_len
                    if progress_cb:
                        progress_cb(chunk_len)

                if len(buffer) != expected_bytes:
                    raise IOError(f"Incomplete HTTP Range read ({len(buffer)}/{expected_bytes} bytes).")
                return bytes(buffer)

            except InterruptedError:
                raise
            except Exception as exc:
                # Hoàn lại số byte đã cộng vào thanh tiến độ trước khi thử lại để không bị tính đúp
                if progress_cb and downloaded_in_attempt:
                    progress_cb(-downloaded_in_attempt)
                last_error = exc
                self._reset_connection()
                if attempt < HTTP_RANGE_MAX_ATTEMPTS - 1:
                    time.sleep(HTTP_RETRY_BASE_DELAY_SECONDS * (attempt + 1))

        raise RuntimeError(f"HTTP Range download failed at offset {start}: {last_error}")

    def read_cached(self, start: int, length: int) -> bytes:
        """Đọc các vùng nhỏ (như mục lục ZIP/header) qua cache khối 128 KB để hạn chế request lặp."""
        if length <= 0 or start >= self.size:
            return b""
        length = min(length, self.size - start)
        if length > self.BLOCK_SIZE * 2:
            return self.fetch_range(start, length)

        collected = bytearray()
        cursor = start
        remaining = length
        while remaining > 0:
            block_index = cursor // self.BLOCK_SIZE
            block_offset = cursor % self.BLOCK_SIZE
            block_data = self._get_block(block_index)
            take_bytes = min(remaining, len(block_data) - block_offset)
            if take_bytes <= 0:
                break
            collected.extend(block_data[block_offset : block_offset + take_bytes])
            cursor += take_bytes
            remaining -= take_bytes
        return bytes(collected)

    def _get_block(self, block_index: int) -> bytes:
        """Trả về khối 128 KB từ cache hoặc tải từ mạng rồi lưu vào bộ đệm FIFO."""
        with self._cache_lock:
            cached = self._block_cache.get(block_index)
            if cached is not None:
                return cached

        block_start = block_index * self.BLOCK_SIZE
        block_data = self.fetch_range(block_start, self.BLOCK_SIZE)
        with self._cache_lock:
            if block_index not in self._block_cache:
                if len(self._cache_order) >= self.MAX_CACHE_BLOCKS:
                    evicted_index = self._cache_order.pop(0)
                    self._block_cache.pop(evicted_index, None)
                self._block_cache[block_index] = block_data
                self._cache_order.append(block_index)
        return block_data

    def close(self) -> None:
        self._reset_connection()


class HttpFileView(io.RawIOBase):
    """Lớp bọc RawIOBase hỗ trợ seek trên HttpRangeClient để dùng trực tiếp với zipfile.ZipFile."""

    def __init__(
        self,
        client: HttpRangeClient,
        base_offset: int = 0,
        sub_size: Optional[int] = None,
    ) -> None:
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
            target_pos = offset
        elif whence == os.SEEK_CUR:
            target_pos = self.pos + offset
        elif whence == os.SEEK_END:
            target_pos = self.size + offset
        else:
            raise io.UnsupportedOperation(f"Unsupported seek whence: {whence}")
        self.pos = max(0, min(target_pos, self.size))
        return self.pos

    def readinto(self, target_buffer: bytearray | memoryview) -> int:
        if self.pos >= self.size:
            return 0
        bytes_to_read = min(len(target_buffer), self.size - self.pos)
        data = self.client.read_cached(self.base_offset + self.pos, bytes_to_read)
        bytes_read = len(data)
        target_buffer[:bytes_read] = data
        self.pos += bytes_read
        return bytes_read
