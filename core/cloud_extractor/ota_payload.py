"""Bộ giải mã Protobuf dạng dây cho Android OTA payload.bin (CrAU v2 / DeltaArchiveManifest)."""

from __future__ import annotations

import bz2
import hashlib
import lzma
from dataclasses import dataclass, field
from typing import Iterator, List, Tuple

PAYLOAD_MAGIC = b"CrAU"
DEFAULT_BLOCK_SIZE_BYTES = 4096

# Các loại thao tác chuẩn của Android update_metadata.proto (InstallOperation.Type)
OP_REPLACE = 0
OP_REPLACE_BZ = 1
OP_SOURCE_COPY = 4
OP_SOURCE_BSDIFF = 5
OP_ZERO = 6
OP_DISCARD = 7
OP_REPLACE_XZ = 8
OP_REPLACE_ZSTD = 14

# Các wire type của Protobuf wire format
_WIRE_TYPE_VARINT = 0
_WIRE_TYPE_FIXED64 = 1
_WIRE_TYPE_LENGTH_DELIMITED = 2
_WIRE_TYPE_FIXED32 = 5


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
    block_size: int = DEFAULT_BLOCK_SIZE_BYTES
    minor_version: int = 0
    security_patch_level: str = ""
    partitions: List[PayloadPartition] = field(default_factory=list)


def _read_varint(buffer: memoryview, offset: int) -> Tuple[int, int]:
    """Đọc số nguyên biến độ dài (LEB128 varint) trong luồng byte Protobuf."""
    value = 0
    bit_shift = 0
    total_length = len(buffer)
    while offset < total_length:
        byte_value = buffer[offset]
        offset += 1
        value |= (byte_value & 0x7F) << bit_shift
        if not (byte_value & 0x80):
            return value, offset
        bit_shift += 7
    raise ValueError("Truncated Protobuf varint in OTA manifest.")


def _iter_protobuf_fields(data: bytes | memoryview) -> Iterator[Tuple[int, int, int | memoryview]]:
    """Duyệt từng trường (field_number, wire_type, raw_value) mà không cần thư viện protobuf ngoài."""
    view = data if isinstance(data, memoryview) else memoryview(data)
    offset = 0
    end_offset = len(view)
    while offset < end_offset:
        tag, offset = _read_varint(view, offset)
        field_number = tag >> 3
        wire_type = tag & 0x07
        if wire_type == _WIRE_TYPE_VARINT:
            varint_value, offset = _read_varint(view, offset)
            yield field_number, wire_type, varint_value
        elif wire_type == _WIRE_TYPE_FIXED64:
            yield field_number, wire_type, view[offset : offset + 8]
            offset += 8
        elif wire_type == _WIRE_TYPE_LENGTH_DELIMITED:
            field_length, offset = _read_varint(view, offset)
            yield field_number, wire_type, view[offset : offset + field_length]
            offset += field_length
        elif wire_type == _WIRE_TYPE_FIXED32:
            yield field_number, wire_type, view[offset : offset + 4]
            offset += 4
        else:
            raise ValueError(f"Unsupported Protobuf wire type: {wire_type}")


def _parse_extent(buffer: memoryview) -> Extent:
    extent = Extent()
    for field_number, _, field_value in _iter_protobuf_fields(buffer):
        if field_number == 1:
            extent.start_block = int(field_value)
        elif field_number == 2:
            extent.num_blocks = int(field_value)
    return extent


def _parse_install_op(buffer: memoryview) -> InstallOp:
    operation = InstallOp()
    for field_number, _, field_value in _iter_protobuf_fields(buffer):
        if field_number == 1:
            operation.op_type = int(field_value)
        elif field_number == 2:
            operation.data_offset = int(field_value)
        elif field_number == 3:
            operation.data_length = int(field_value)
        elif field_number == 6:
            operation.dst_extents.append(_parse_extent(field_value))  # type: ignore[arg-type]
        elif field_number == 8:
            operation.data_sha256_hash = bytes(field_value)  # type: ignore[arg-type]
    return operation


def _parse_partition_update(buffer: memoryview, block_size: int) -> PayloadPartition:
    """Giải mã một mục PartitionUpdate và tự tính kích thước dự phòng từ dst_extents nếu manifest thiếu."""
    partition = PayloadPartition()
    for field_number, _, field_value in _iter_protobuf_fields(buffer):
        if field_number == 1:
            partition.name = bytes(field_value).decode("utf-8", errors="replace")  # type: ignore[arg-type]
        elif field_number == 7:
            for info_field, _, info_value in _iter_protobuf_fields(field_value):  # type: ignore[arg-type]
                if info_field == 1:
                    partition.size_bytes = int(info_value)
                elif info_field == 2:
                    partition.sha256_hash = bytes(info_value)  # type: ignore[arg-type]
        elif field_number == 8:
            partition.operations.append(_parse_install_op(field_value))  # type: ignore[arg-type]

    if partition.size_bytes == 0 and partition.operations:
        max_blocks = 0
        for op in partition.operations:
            for extent in op.dst_extents:
                max_blocks = max(max_blocks, extent.start_block + extent.num_blocks)
        partition.size_bytes = max_blocks * block_size
    return partition


def parse_payload_manifest(raw_manifest: bytes) -> PayloadManifest:
    """Giải mã DeltaArchiveManifest từ payload.bin (trích xuất block_size, patch level và danh sách phân vùng)."""
    manifest = PayloadManifest()
    raw_partitions: List[bytes] = []
    for field_number, _, field_value in _iter_protobuf_fields(raw_manifest):
        if field_number == 3:
            manifest.block_size = int(field_value)
        elif field_number == 12:
            manifest.minor_version = int(field_value)
        elif field_number == 13:
            raw_partitions.append(bytes(field_value))  # type: ignore[arg-type]
        elif field_number == 18:
            manifest.security_patch_level = bytes(field_value).decode("utf-8", errors="replace")  # type: ignore[arg-type]

    for raw_partition in raw_partitions:
        manifest.partitions.append(_parse_partition_update(memoryview(raw_partition), manifest.block_size))
    return manifest


def decompress_ota_op(op: InstallOp, raw_data: bytes) -> bytes:
    """Kiểm tra SHA-256 của chunk OTA (nếu có) rồi giải nén theo op_type tương ứng."""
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
