#!/usr/bin/env python3
import argparse
import struct
import sys
from pathlib import Path

PT_LOAD = 1
PF_X, PF_W, PF_R = 1, 2, 4


def main():
    parser = argparse.ArgumentParser(description="Change EI_ABIVERSION in a PS4/PS5 SPRX file")
    parser.add_argument("file")
    parser.add_argument("--abi", "-a", type=int, default=3)
    parser.add_argument("--keep-rx", action="store_true",
                        help="leave R+X code segments alone (PS5 games reject them)")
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

    phoff, = struct.unpack_from("<Q", data, elf + 0x20)
    phentsize, phnum = struct.unpack_from("<HH", data, elf + 0x36)
    changed = 0

    if args.abi >= 2 and not args.keep_rx:
        for i in range(phnum):
            at = elf + phoff + i * phentsize
            p_type, p_flags = struct.unpack_from("<II", data, at)
            if p_type == PT_LOAD and p_flags & PF_X and p_flags & PF_R:
                struct.pack_into("<I", data, at + 4, p_flags & ~PF_R)
                print(f"Segment {i}: R+X -> X only (offset 0x{at + 4:x})")
                changed += 1

    if changed:
        print("Note: the loader must make this code readable again before it runs")

    out_path = path.with_name(f"{path.stem}_abi{args.abi}{path.suffix}")
    out_path.write_bytes(data)
    print(f"Saved as: {out_path}")
    print(f"Size: {len(data):,} bytes")


if __name__ == "__main__":
    main()
