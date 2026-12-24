#!/usr/bin/env python3
import argparse
import struct
import sys
from pathlib import Path

PT_LOAD = 1
PT_GNU_RELRO = 0x6474E552
PT_SCE_PROCPARAM = 0x61000001
PT_SCE_MODULEPARAM = 0x61000002
PT_SCE_RELRO = 0x61000010
PF_X, PF_W, PF_R = 1, 2, 4

SELF_MAGIC = 0x1D3D154F
PROCPARAM_MAGIC = 0x4942524F
MODULEPARAM_MAGIC = 0x3C13F4BF
MODULEPARAM_SIZE = 0x20
PADDING = 0x100


def program_headers(data, elf):
    phoff, = struct.unpack_from("<Q", data, elf + 0x20)
    phentsize, phnum = struct.unpack_from("<HH", data, elf + 0x36)
    headers = []
    for i in range(phnum):
        at = elf + phoff + i * phentsize
        headers.append((at,) + struct.unpack_from("<IIQQQQQQ", data, at))
    return headers


def file_offset(data, elf, headers, offset, length):
    if elf == 0:
        return offset if offset + length <= len(data) else None
    if struct.unpack_from("<I", data, 0)[0] != SELF_MAGIC:
        return None
    entries, = struct.unpack_from("<H", data, 0x18)
    for i in range(entries):
        props, where, size, _ = struct.unpack_from("<QQQQ", data, 0x20 + i * 0x20)
        segment = (props >> 20) & 0xFFF
        if not props & 0x800 or props & 0xA or segment >= len(headers):
            continue
        start = headers[segment][3]
        if start <= offset and offset + length <= start + size:
            found = where + offset - start
            return found if found + length <= len(data) else None
    return None


def read_sdk(path):
    data = Path(path).read_bytes()
    elf = data.find(b"\x7fELF")
    if elf == -1:
        sys.exit(f"Error: ELF header not found in {path}")
    headers = program_headers(data, elf)
    for at, p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align in headers:
        if p_type not in (PT_SCE_PROCPARAM, PT_SCE_MODULEPARAM):
            continue
        where = file_offset(data, elf, headers, p_offset, 0x18)
        if where is None:
            sys.exit(f"Error: the param of {path} is encrypted or out of range")
        magic, version, sdk, ps5_sdk = struct.unpack_from("<IIII", data, where + 8)
        if magic not in (PROCPARAM_MAGIC, MODULEPARAM_MAGIC) or not ps5_sdk:
            sys.exit(f"Error: {path} has no PS5 SDK version")
        return sdk, ps5_sdk
    sys.exit(f"Error: {path} has no process or module param")


def ps5_module_param(data, elf, sdk, ps5_sdk):
    headers = program_headers(data, elf)
    param = next((h for h in headers if h[1] == PT_SCE_MODULEPARAM), None)
    if param is None:
        return "no module param"
    where = file_offset(data, elf, headers, param[3], 0x10)
    if where is None:
        return "the module param is not readable"
    magic, version = struct.unpack_from("<II", data, where + 8)
    if magic != MODULEPARAM_MAGIC:
        return "the module param has no magic"
    if version >= 3 and param[6] >= MODULEPARAM_SIZE:
        return "the module param is already in the PS5 layout"

    for index, (at, p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align) in enumerate(headers):
        if p_type not in (PT_LOAD, PT_SCE_RELRO) or p_flags & (PF_X | PF_W):
            continue
        if p_filesz > p_memsz or p_filesz < PADDING:
            continue
        end = p_offset + p_filesz
        place = (end - MODULEPARAM_SIZE) & ~7
        tail = file_offset(data, elf, headers, end - PADDING, PADDING)
        if tail is None or any(data[tail:tail + PADDING]):
            continue
        if any(other[1] not in (PT_LOAD, PT_SCE_RELRO, PT_GNU_RELRO, PT_SCE_MODULEPARAM)
               and other[6] and other[3] < place + MODULEPARAM_SIZE and other[3] + other[6] > place
               for other in headers if other is not headers[index]):
            continue

        struct.pack_into("<QIIIIII", data, tail + PADDING - (end - place),
                         MODULEPARAM_SIZE, MODULEPARAM_MAGIC, 3, sdk, ps5_sdk, 1, 0)
        vaddr = p_vaddr + place - p_offset
        struct.pack_into("<QQQQQ", data, param[0] + 8, place, vaddr, vaddr,
                         MODULEPARAM_SIZE, MODULEPARAM_SIZE)
        return (f"wrote a PS5 module param (SDK 0x{sdk:08x}, PS5 SDK 0x{ps5_sdk:08x}) "
                f"at 0x{vaddr:x} in the padding of segment {index}")

    return "no read-only segment has room for a PS5 module param"


def main():
    parser = argparse.ArgumentParser(description="Change EI_ABIVERSION in a PS4/PS5 SPRX file")
    parser.add_argument("file")
    parser.add_argument("--abi", "-a", type=int, default=3)
    parser.add_argument("--keep-rx", action="store_true",
                        help="leave R+X code segments alone (PS5 games reject them)")
    parser.add_argument("--eboot", help="copy the SDK versions from this game's eboot.bin")
    parser.add_argument("--sdk", type=lambda v: int(v, 0), help="PS4 SDK version, e.g. 0x13090001")
    parser.add_argument("--ps5-sdk", type=lambda v: int(v, 0), help="PS5 SDK version, e.g. 0x12000038")
    args = parser.parse_args()

    if not (0 <= args.abi <= 255):
        sys.exit("Error: ABI must be 0-255")

    path = Path(args.file)
    if not path.is_file():
        sys.exit(f"Error: File not found: {path}")

    data = bytearray(path.read_bytes())
    elf = data.find(b"\x7fELF")
    if elf == -1 or elf + 64 > len(data):
        sys.exit("Error: ELF header not found")

    old_abi = data[elf + 8]
    data[elf + 8] = args.abi
    print(f"Changed ABI: {old_abi} -> {args.abi} (offset 0x{elf + 8:x})")

    changed = 0

    if args.abi >= 2 and not args.keep_rx:
        for i, (at, p_type, p_flags, *_) in enumerate(program_headers(data, elf)):
            if p_type == PT_LOAD and p_flags & PF_X and p_flags & PF_R:
                struct.pack_into("<I", data, at + 4, p_flags & ~PF_R)
                print(f"Segment {i}: R+X -> X only (offset 0x{at + 4:x})")
                changed += 1

    if changed:
        print("Note: the loader must make this code readable again before it runs")

    if old_abi < 2 and args.abi >= 2:
        sdk, ps5_sdk = read_sdk(args.eboot) if args.eboot else (args.sdk, args.ps5_sdk)
        if sdk is None or ps5_sdk is None:
            print("Warning: kept the PS4 module param; games built with newer PS5 SDKs "
                  "refuse it with 0x80020063, pass --eboot or --sdk and --ps5-sdk")
        else:
            print(f"Module param: {ps5_module_param(data, elf, sdk, ps5_sdk)}")

    out_path = path.with_name(f"{path.stem}_abi{args.abi}{path.suffix}")
    out_path.write_bytes(data)
    print(f"Saved as: {out_path}")
    print(f"Size: {len(data):,} bytes")


if __name__ == "__main__":
    main()
