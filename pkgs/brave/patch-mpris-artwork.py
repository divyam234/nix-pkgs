"""Raise Chromium's system media artwork request from 150px to 512px.

Fingerprint the ObserveImages argument setup, not offsets or version numbers.
Mask register allocation and call displacement, but require one unique match.
Verified against Brave 1.99.55 (AArch64) and 1.101.66 (both architectures).
Upstream: content/browser/media/system_media_controls/
system_media_controls_notifier.cc (kDesiredImageSize).
"""

import argparse
import mmap
import struct
from pathlib import Path


def patch_artwork(path, check=False):
    with Path(path).open("rb" if check else "r+b") as binary:
        access = mmap.ACCESS_READ if check else mmap.ACCESS_WRITE
        with mmap.mmap(binary.fileno(), 0, access=access) as data:
            if data[:6] != b"\x7fELF\x02\x01":
                raise ValueError("expected a little-endian ELF64 executable")
            machine = struct.unpack_from("<H", data, 18)[0]
            if machine == 183:
                # mov w1,wzr; mov w2,71; mov w3,150/512.
                prefix = bytes.fromhex("e1031f2a e2088052")
                old = bytes.fromhex("c3128052")
                new = bytes.fromhex("03408052")
            elif machine == 62:
                # xor esi,esi; mov edx,71; mov ecx,150/512.
                prefix = bytes.fromhex("31f6 ba47000000 b9")
                old = bytes.fromhex("96000000")
                new = bytes.fromhex("00020000")
            else:
                raise ValueError(f"unsupported ELF machine: {machine}")

            section_offset = struct.unpack_from("<Q", data, 40)[0]
            section_size, section_count, names_index = struct.unpack_from("<HHH", data, 58)
            if section_size != 64 or not 0 < names_index < section_count:
                raise ValueError("unexpected ELF section table")
            if section_offset + section_size * section_count > len(data):
                raise ValueError("ELF section table is out of bounds")
            names_offset, names_size = struct.unpack_from(
                "<QQ", data, section_offset + names_index * section_size + 24
            )
            names = data[names_offset : names_offset + names_size]
            text = []
            for index in range(section_count):
                header = section_offset + index * section_size
                name_offset = struct.unpack_from("<I", data, header)[0]
                if names[name_offset:].split(b"\0", 1)[0] == b".text":
                    text.append(struct.unpack_from("<QQ", data, header + 24))
            if len(text) != 1:
                raise ValueError("expected exactly one .text section")
            start, size = text[0]
            end = start + size
            if end > len(data):
                raise ValueError(".text section is out of bounds")

            def valid_call(offset, length):
                after = offset + length
                if machine == 183:
                    # mov x0,xN before the constants; BL after them.
                    return (
                        offset >= start + 4
                        and offset % 4 == 0
                        and after + 4 <= end
                        and struct.unpack_from("<I", data, offset - 4)[0]
                        & 0xFFE0FFFF == 0xAA0003E0
                        and struct.unpack_from("<I", data, after)[0]
                        & 0xFC000000 == 0x94000000
                    )
                # mov rdi,rN before the constants; mov r8,rN; call rel32 after.
                return (
                    offset >= start + 3
                    and after + 8 <= end
                    and data[offset - 3] in (0x48, 0x4C)
                    and data[offset - 2] == 0x89
                    and data[offset - 1] & 0xC7 == 0xC7
                    and data[after] in (0x49, 0x4D)
                    and data[after + 1] == 0x89
                    and data[after + 2] & 0xC7 == 0xC0
                    and data[after + 3] == 0xE8
                )

            def matches(value):
                pattern = prefix + value
                offsets = []
                offset = data.find(pattern, start, end)
                while offset != -1:
                    if valid_call(offset, len(pattern)):
                        offsets.append(offset + len(prefix))
                    offset = data.find(pattern, offset + 1, end)
                return offsets

            original, patched = matches(old), matches(new)
            if check:
                if original or len(patched) != 1:
                    raise ValueError("expected exactly one patched 512px artwork request")
                print(f"MPRIS artwork: verified 512px request at {patched[0]:#x}")
                return
            if len(original) != 1 or patched:
                raise ValueError(
                    f"expected one unpatched artwork request, found "
                    f"{len(original)} original and {len(patched)} patched; recheck Brave"
                )
            offset = original[0]
            data[offset : offset + len(new)] = new
            data.flush()
            print(f"MPRIS artwork: patched 150px -> 512px at {offset:#x}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without modifying the binary")
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    try:
        patch_artwork(args.binary, args.check)
    except (ValueError, struct.error) as error:
        parser.exit(1, f"MPRIS artwork patch failed: {error}\n")
