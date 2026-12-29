"""Vá tĩnh lệnh ARM64 chèn `androidboot.hwc=global` cho tệp `ABL.efi` / `LinuxLoader.efi`.

Giữ nguyên 100% thuật toán 3 chiến lược của `add_hwc_global.py` (toolkit-windows-cu)
nhưng chạy trực tiếp trong tiến trình Python để tương thích hoàn toàn với bản đóng gói
PyInstaller `.exe` (không phụ thuộc trình thông dịch Python bên ngoài).
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Tuple

INST_UNKNOWN = 0
INST_MOV_X = 9
INST_MOV_W = 10
INST_MOVZ_W = 11
INST_ADRP = 12
INST_ADD_X_IMM = 13
INST_ADR = 27

HWC_CMDLINE_KEY = " androidboot.hwc="


class DecodedInst:
    """Biểu diễn tối giản một lệnh AArch64 phục vụ nhận dạng mẫu vá HWC."""

    __slots__ = ("type", "raw", "rt", "rn", "rm", "imm", "simm")

    def __init__(
        self,
        inst_type: int = INST_UNKNOWN,
        raw: int = 0,
        rt: int = 0,
        rn: int = 0,
        rm: int = 0,
        imm: int = 0,
        simm: int = 0,
    ) -> None:
        self.type = inst_type
        self.raw = raw
        self.rt = rt
        self.rn = rn
        self.rm = rm
        self.imm = imm
        self.simm = simm


def _sign_extend(value: int, bits: int) -> int:
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return value


def _read_instr(buf: bytearray, offset: int) -> int:
    return buf[offset] | (buf[offset + 1] << 8) | (buf[offset + 2] << 16) | (buf[offset + 3] << 24)


def _write_instr(buf: bytearray, offset: int, value: int) -> None:
    buf[offset : offset + 4] = bytes(
        (
            value & 0xFF,
            (value >> 8) & 0xFF,
            (value >> 16) & 0xFF,
            (value >> 24) & 0xFF,
        )
    )


def decode_inst(raw: int) -> DecodedInst:
    """Giải mã nhóm lệnh ARM64 (ADR, ADRP, ADD imm, MOV X/W, MOVZ W)."""
    if (raw & 0x9F000000) == 0x10000000:
        immlo = (raw >> 29) & 3
        immhi = (raw >> 5) & 0x7FFFF
        simm = _sign_extend((immhi << 2) | immlo, 21)
        return DecodedInst(INST_ADR, raw, rt=raw & 0x1F, simm=simm)
    if (raw & 0x9F000000) == 0x90000000:
        immlo = (raw >> 29) & 3
        immhi = (raw >> 5) & 0x7FFFF
        simm = _sign_extend((immhi << 2) | immlo, 21) << 12
        return DecodedInst(INST_ADRP, raw, rt=raw & 0x1F, simm=simm)
    if (raw & 0x7F800000) == 0x11000000 and (raw & 0x80000000):
        imm = (raw >> 10) & 0xFFF
        if raw & 0x00400000:
            imm <<= 12
        return DecodedInst(INST_ADD_X_IMM, raw, rt=raw & 0x1F, rn=(raw >> 5) & 0x1F, imm=imm)
    if (raw & 0xFFE0FFE0) == 0xAA0003E0:
        return DecodedInst(INST_MOV_X, raw, rt=raw & 0x1F, rn=31, rm=(raw >> 16) & 0x1F)
    if (raw & 0xFFE0FFE0) == 0x2A0003E0:
        return DecodedInst(INST_MOV_W, raw, rt=raw & 0x1F, rn=31, rm=(raw >> 16) & 0x1F)
    if (raw & 0xFF800000) == 0x52800000:
        return DecodedInst(INST_MOVZ_W, raw, rt=raw & 0x1F, imm=(raw >> 5) & 0xFFFF)
    return DecodedInst(INST_UNKNOWN, raw, rt=raw & 0x1F, rn=(raw >> 5) & 0x1F, rm=(raw >> 16) & 0x1F)


def _decode_at(buf: bytearray, offset: int) -> DecodedInst:
    return decode_inst(_read_instr(buf, offset))


def _str_at(buf: bytearray, offset: int, text: str) -> bool:
    if offset < 0:
        return False
    needle = text.encode("ascii")
    return offset + len(needle) < len(buf) and buf[offset : offset + len(needle)] == needle


def _calc_adrl_file_offset(buf: bytearray, adrp_offset: int, load_base: int = 0) -> int:
    inst0 = _decode_at(buf, adrp_offset)
    inst1 = _decode_at(buf, adrp_offset + 4)
    if inst0.type != INST_ADRP or inst1.type != INST_ADD_X_IMM:
        return -1
    if inst1.rt != inst0.rt or inst1.rn != inst0.rt:
        return -1
    page_pc = (load_base + adrp_offset) & ~0xFFF
    return page_pc + inst0.simm + inst1.imm - load_base


def _calc_adr_file_offset(buf: bytearray, adr_offset: int, load_base: int = 0) -> int:
    inst = _decode_at(buf, adr_offset)
    if inst.type != INST_ADR:
        return -1
    return load_base + adr_offset + inst.simm - load_base


def _is_bl(raw: int) -> bool:
    return (raw & 0xFC000000) == 0x94000000


def _decode_branch_target(raw: int, offset: int) -> int:
    imm26 = raw & 0x03FFFFFF
    if imm26 & 0x02000000:
        imm26 -= 0x04000000
    return offset + (imm26 << 2)


def _encode_b(offset: int, target: int) -> int:
    return 0x14000000 | (((target - offset) >> 2) & 0x03FFFFFF)


def _encode_bl(offset: int, target: int) -> int:
    return 0x94000000 | (((target - offset) >> 2) & 0x03FFFFFF)


def _encode_adr(rd: int, offset: int, target: int) -> Optional[int]:
    imm = target - offset
    if imm < -(1 << 20) or imm >= (1 << 20):
        return None
    imm21 = imm & 0x1FFFFF
    return 0x10000000 | ((imm21 & 3) << 29) | ((imm21 >> 2) << 5) | (rd & 0x1F)


def _encode_adrp(rd: int, offset: int, target: int) -> int:
    imm = ((target & ~0xFFF) - (offset & ~0xFFF)) >> 12
    imm21 = imm & 0x1FFFFF
    return 0x90000000 | ((imm21 & 3) << 29) | ((imm21 >> 2) << 5) | (rd & 0x1F)


def _encode_add_x_imm(rd: int, rn: int, imm: int) -> int:
    return 0x91000000 | ((imm & 0xFFF) << 10) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def _encode_movz_w(rd: int, imm16: int) -> int:
    return 0x52800000 | ((imm16 & 0xFFFF) << 5) | (rd & 0x1F)


def _is_mov_x_reg(inst: DecodedInst, rt: int, rm: int) -> bool:
    return inst.type == INST_MOV_X and inst.rt == rt and inst.rm == rm


def _find_zero_cave_padded(buf: bytearray, start: int, min_len: int, pad: int = 0x2C) -> int:
    """Tìm vùng byte 0x00 căn lề 4 byte đủ chứa chuỗi/trampoline sau phần đệm."""
    idx = max(0, (start + 3) & ~3)
    while idx <= len(buf) - min_len:
        if buf[idx] != 0:
            idx += 4
            continue
        run_start = idx
        while idx < len(buf) and buf[idx] == 0:
            idx += 1
        cave = (run_start + pad + 3) & ~3
        if cave + min_len <= idx:
            return cave
        idx = (idx + 3) & ~3
    return -1


def _find_or_create_global_string(buf: bytearray, start: int, ref_offset: int) -> int:
    needle = b"global\0"
    offset = buf.find(needle)
    while offset >= 0:
        if _encode_adr(2, ref_offset, offset) is not None:
            return offset
        offset = buf.find(needle, offset + 1)

    cave = _find_zero_cave_padded(buf, start, 0x20, pad=0x10)
    if cave < 0:
        return -1
    global_offset = cave + 3
    if _encode_adr(2, ref_offset, global_offset) is None:
        return -1
    # Ghi tiền tố đánh dấu <!> giống add_hwc_global.py gốc để dễ nhận diện khi kiểm tra lại
    buf[cave : cave + 10] = b"<!>global\0"
    return global_offset


def _patch_hwc_entry_value(
    buf: bytearray,
    hwc_key: str,
    load_base: int,
    emit: Callable[[str], None],
) -> int:
    """Chiến lược 1: đổi trực tiếp con trỏ tham số chuỗi giá trị + độ dài thành 'global' (6)."""
    patched = 0
    for idx in range(0, len(buf) - 36, 4):
        a0 = _decode_at(buf, idx)
        a1 = _decode_at(buf, idx + 4)
        if a0.type != INST_ADRP or a1.type != INST_ADD_X_IMM or a1.rt != a0.rt or a1.rn != a0.rt:
            continue
        if a0.rt != 1:
            continue
        hwc_str_off = _calc_adrl_file_offset(buf, idx, load_base)
        if not _str_at(buf, hwc_str_off, hwc_key):
            continue

        value_arg = _decode_at(buf, idx + 8)
        flag_arg = _decode_at(buf, idx + 12)
        old_list_arg = _decode_at(buf, idx + 16)
        key_len_arg = _decode_at(buf, idx + 20)
        value_len_arg = _decode_at(buf, idx + 24)
        call = _read_instr(buf, idx + 28)

        if value_arg.type != INST_ADD_X_IMM or value_arg.rt != 2:
            if value_arg.type == INST_ADR and value_arg.rt == 2:
                value_off = _calc_adr_file_offset(buf, idx + 8, load_base)
                if (
                    _str_at(buf, value_off, "global")
                    and value_len_arg.type == INST_MOVZ_W
                    and value_len_arg.rt == 5
                    and value_len_arg.imm == 6
                ):
                    emit(f"androidboot.hwc entry already points to global at 0x{idx:X}")
                    patched += 1
            continue
        if flag_arg.type != INST_MOVZ_W or flag_arg.rt != 0 or flag_arg.imm != 1:
            continue
        if old_list_arg.type != INST_MOV_X or old_list_arg.rt != 3:
            continue
        if key_len_arg.type != INST_MOV_W or key_len_arg.rt != 4:
            continue
        if value_len_arg.type not in (INST_MOV_W, INST_MOVZ_W) or value_len_arg.rt != 5 or not _is_bl(call):
            continue

        global_off = _find_or_create_global_string(buf, hwc_str_off + len(hwc_key) + 1, idx + 8)
        if global_off < 0:
            continue
        adr = _encode_adr(2, idx + 8, global_off)
        if adr is None:
            continue

        emit(f"Found androidboot.hwc entry patch site at 0x{idx:X}, global string 0x{global_off:X}")
        _write_instr(buf, idx + 8, adr)
        _write_instr(buf, idx + 24, _encode_movz_w(5, 6))
        patched += 1
    return patched


def _patch_hwc_append_pointer(
    buf: bytearray,
    hwc_key: str,
    load_base: int,
    emit: Callable[[str], None],
) -> int:
    """Chiến lược 3: chèn trampoline qua zero-cave tại cặp lệnh append chuỗi cmdline."""
    patched = 0
    for idx in range(0, len(buf) - 36, 4):
        a0 = _decode_at(buf, idx)
        a1 = _decode_at(buf, idx + 4)
        if a0.type != INST_ADRP or a1.type != INST_ADD_X_IMM or a1.rt != a0.rt or a1.rn != a0.rt:
            continue
        if a0.rt != 2:
            continue
        hwc_str_off = _calc_adrl_file_offset(buf, idx, load_base)
        if not _str_at(buf, hwc_str_off, hwc_key):
            continue

        if not _is_mov_x_reg(_decode_at(buf, idx + 8), 0, 24):
            continue
        if not _is_mov_x_reg(_decode_at(buf, idx + 12), 1, 23):
            continue
        first_call = _read_instr(buf, idx + 16)
        if not _is_bl(first_call):
            continue
        if not _is_mov_x_reg(_decode_at(buf, idx + 20), 0, 24):
            continue
        if not _is_mov_x_reg(_decode_at(buf, idx + 24), 1, 23):
            continue
        value_arg = _decode_at(buf, idx + 28)
        if value_arg.type != INST_MOV_X or value_arg.rt != 2:
            continue
        second_call = _read_instr(buf, idx + 32)
        if not _is_bl(second_call):
            continue
        if _decode_branch_target(first_call, idx + 16) != _decode_branch_target(second_call, idx + 32):
            continue

        cave = _find_zero_cave_padded(buf, hwc_str_off + len(hwc_key) + 1, 0x40)
        if cave < 0:
            continue
        global_off = cave + 0x20
        mov_off = idx + 28
        call_off = idx + 32
        emit(f"Found androidboot.hwc append patch site at 0x{mov_off:X}, cave 0x{cave:X}")
        _write_instr(buf, cave, _encode_adrp(2, cave, global_off))
        _write_instr(buf, cave + 4, _encode_add_x_imm(2, 2, global_off & 0xFFF))
        _write_instr(buf, cave + 8, _encode_b(cave + 8, call_off))
        buf[global_off : global_off + 7] = b"global\0"
        _write_instr(buf, mov_off, _encode_b(mov_off, cave))
        patched += 1
    return patched


def patch_hwc_global(
    buf: bytearray,
    load_base: int = 0,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[int, List[str]]:
    """Áp dụng lần lượt 3 chiến lược vá `androidboot.hwc=global` trực tiếp trên bộ đệm `buf`."""
    messages: List[str] = []

    def emit(text: str) -> None:
        messages.append(text)
        if log_cb:
            log_cb(text)

    patched = _patch_hwc_entry_value(buf, HWC_CMDLINE_KEY, load_base, emit)
    if patched:
        emit(f"HWC global patch applied: {patched} location(s)")
        return patched, messages

    # Chiến lược 2: truy ngược lời gọi điền buffer trên stack và rẽ nhánh sang trampoline copy 'global'
    patched = 0
    for idx in range(0, len(buf) - 16, 4):
        a0 = _decode_at(buf, idx)
        a1 = _decode_at(buf, idx + 4)
        if a0.type != INST_ADRP or a1.type != INST_ADD_X_IMM or a1.rt != a0.rt or a1.rn != a0.rt:
            continue
        hwc_str_off = _calc_adrl_file_offset(buf, idx, load_base)
        if not _str_at(buf, hwc_str_off, HWC_CMDLINE_KEY):
            continue
        value_arg = _decode_at(buf, idx + 8)
        if value_arg.type != INST_ADD_X_IMM or value_arg.rt != 2 or value_arg.rn != 31:
            continue
        fill_call = -1
        for back_idx in range(idx - 4, max(idx - 0x300, 4) - 1, -4):
            prev_inst = _decode_at(buf, back_idx - 4)
            raw = _read_instr(buf, back_idx)
            if (
                prev_inst.type == INST_ADD_X_IMM
                and prev_inst.rt == 0
                and prev_inst.rn == 31
                and prev_inst.imm == value_arg.imm
                and _is_bl(raw)
            ):
                fill_call = back_idx
                break
        if fill_call < 0:
            continue
        copy_fn = -1
        for back_idx in range(fill_call - 4, max(fill_call - 0x80, 4) - 1, -4):
            raw = _read_instr(buf, back_idx)
            prev_inst = _decode_at(buf, back_idx - 4)
            target = _decode_branch_target(raw, back_idx)
            if _is_bl(raw) and prev_inst.type == INST_MOVZ_W and prev_inst.rt == 1 and 0 < target < fill_call:
                copy_fn = target
                break
        if copy_fn < 0:
            continue
        cave = _find_zero_cave_padded(buf, hwc_str_off + len(HWC_CMDLINE_KEY) + 1, 0x40)
        if cave < 0:
            continue
        global_off = cave + 0x20
        emit(f"Found androidboot.hwc patch site at 0x{idx:X}, fill call 0x{fill_call:X}, cave 0x{cave:X}")
        _write_instr(buf, cave, _encode_adrp(2, cave, global_off))
        _write_instr(buf, cave + 4, _encode_add_x_imm(2, 2, global_off & 0xFFF))
        _write_instr(buf, cave + 8, _encode_movz_w(1, 0x10))
        _write_instr(buf, cave + 12, _encode_bl(cave + 12, copy_fn))
        _write_instr(buf, cave + 16, _encode_b(cave + 16, fill_call + 4))
        buf[global_off : global_off + 7] = b"global\0"
        _write_instr(buf, fill_call, _encode_b(fill_call, cave))
        patched += 1

    if patched == 0:
        patched = _patch_hwc_append_pointer(buf, HWC_CMDLINE_KEY, load_base, emit)

    emit(f"HWC global patch applied: {patched} location(s)" if patched else "HWC global patch site not found")
    return patched, messages


def patch_hwc_global_file(
    input_efi: Path,
    output_efi: Path,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[bool, str]:
    """Đọc tệp `ABL.efi`, áp dụng vá HWC Global và lưu ra `output_efi` khi khớp duy nhất 1 vị trí."""
    if not input_efi.is_file():
        return False, f"Input file not found: {input_efi}"

    data = bytearray(input_efi.read_bytes())
    patched, messages = patch_hwc_global(data, log_cb=log_cb)
    if patched == 0:
        messages.append("HWC global patch not applied")
        return False, "\n".join(messages)
    if patched > 1:
        messages.append(f"Multiple HWC global patch sites found ({patched}); verify output manually")
        return False, "\n".join(messages)

    output_efi.parent.mkdir(parents=True, exist_ok=True)
    output_efi.write_bytes(data)
    saved_msg = f"Saved to {output_efi}"
    messages.append(saved_msg)
    if log_cb:
        log_cb(saved_msg)
    return True, "\n".join(messages)
