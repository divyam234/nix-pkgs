# /// script
# requires-python = ">=3.10"
# dependencies = ["capstone"]
# ///
"""Retarget Sublime Text license patches from one stable build to the next.

The nix-pkgs ``sublime`` package carries hex patches (xxd) against the
``sublime_text`` binary. Those patches are version-specific: every upstream
release moves the code. This script re-derives them for a new build by
locating each site in the new binary from a known-good reference entry in
``patches.json`` (stable 4200 table by default), and emitting the new JSON
entry plus the xxd lines.

Usage (run from anywhere; uv fetches the ``capstone`` dependency)::

    uv run pkgs/sublime/gen_patches.py update \\
        --ref-version 4200 --new-version 4215 \\
        --tarball https://download.sublimetext.com/sublime_text_build_4215_x64.tar.xz \\
        --arm-tarball https://download.sublimetext.com/sublime_text_build_4215_arm64.tar.xz \\
        --write

``--write`` inserts the new entry into patches.json (refuses to overwrite
without ``--force``). Without it, the entry is printed for review.
``--arm-tarball`` additionally retargets the ``aarch64-linux`` entry (stored
under ``arches`` in patches.json) from the reference version's ARM entry, so
both arches move to the new build in one invocation. ``--arm-only`` retargets
just the ARM entry of an already-existing version entry.

Method (per site kind):

* ``anchor`` (shared validation function): masked 220B body search.
* ``nop-call``: masked pre/post context search around the 5-byte call, then
  verify the call resolves to the anchor entry. Fallback: score every caller
  of the anchor by context similarity and take the best pair.
* ``entry-ret0``: string-xref location (see below), on both arches.

RIP-relative rel32/disp32 bytes are masked at search time, so only real code
drift can break a match. Every located site is re-verified: pristine bytes
are snapshotted as the new entry's ``original`` field, and the nix build
precondition-checks them before patching.

Both arches primarily use the same locator scheme (same-arch only;
cross-arch bodies never match): ``entry-ret0`` functions are located by
scoring eh_frame function ranges by the distinctive string xrefs recorded
in each patch's ``locator_strings`` field (must be the unique best, primary
string present); the two ``nop-call`` sites are the 5000ms/15000ms call
pair to one small anchor function (timeouts in each patch's
``call_timeout`` field). String location is the only entry-ret0 path on
both arches: if it cannot match uniquely, generation fails loudly rather
than guessing. The ARM scan is pure-stdlib AArch64 decoding
(ADRP/ADD/MOVZ/BL); the x64 scan uses capstone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tarfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_JSON = os.path.join(HERE, "patches.json")
CACHE_DIR = os.path.expanduser("~/.cache/sublime-patchgen")

REX_PREFIXES = {0x40, 0x41, 0x44, 0x45, 0x48, 0x49, 0x4C, 0x4D}
MODRM_OPS = {0x8D, 0x8B, 0x89, 0x8F, 0x03, 0x0B, 0x33, 0x3B, 0x2B, 0x23, 0x39, 0x63}
NOP_WINDOWS = [(-48, 16), (-40, 16), (-32, 12), (-24, 12)]


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------
# binary helpers
# --------------------------------------------------------------------------


def exec_delta(data: bytes) -> int:
    """File-offset -> vaddr delta for the executable PT_LOAD segment."""
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_offset, p_vaddr = struct.unpack_from("<IIQQ", data, off)
        if p_type == 1 and (p_flags & 1) and (p_flags & 4):  # PT_LOAD, X+R
            return p_vaddr - p_offset
    raise ValueError("no executable PT_LOAD segment found")


def mask_bytes(data: bytes) -> list:
    """Mask RIP-relative rel32/disp32 fields; returns bytes/None list."""
    out: list = []
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        if b in (0xE8, 0xE9) and i + 4 < n:
            out += [b, None, None, None, None]
            i += 5
            continue
        if b == 0x0F and i + 1 < n and 0x80 <= data[i + 1] <= 0x8F and i + 5 < n:
            out += [b, data[i + 1], None, None, None, None]
            i += 6
            continue
        j = i
        if data[j] in REX_PREFIXES and j + 1 < n:
            j += 1
        op = data[j]
        if op in MODRM_OPS and j + 1 < n and (data[j + 1] & 0xC7) == 0x05 and j + 5 < n:
            out += list(data[i : j + 2]) + [None] * 4
            i = j + 6
            continue
        if op == 0xFF and j + 1 < n and (data[j + 1] & 0xC7) == 0x05 and j + 5 < n:
            out += list(data[i : j + 2]) + [None] * 4
            i = j + 6
            continue
        if op == 0xC7 and j + 1 < n and (data[j + 1] & 0xC7) == 0x05 and j + 9 < n:
            out += list(data[i : j + 2]) + [None] * 4 + list(data[j + 6 : j + 10])
            i = j + 10
            continue
        out.append(b)
        i += 1
    return out


def compile_masked(masked: list) -> "re.Pattern[bytes]":
    parts = [b"." if x is None else re.escape(bytes([x])) for x in masked]
    return re.compile(b"".join(parts), re.DOTALL)


def find_all(blob: bytes, masked: list, cap: int = 8) -> list[int]:
    rx = compile_masked(masked)
    hits = []
    for m in rx.finditer(blob):
        hits.append(m.start())
        if len(hits) >= cap:
            break
    return hits


def fixed_count(masked: list) -> int:
    return sum(1 for x in masked if x is not None)


def callers_of(blob: bytes, target: int) -> list[int]:
    hits = []
    for i in range(len(blob) - 5):
        if (
            blob[i] == 0xE8
            and struct.unpack_from("<i", blob, i + 1)[0] + i + 5 == target
        ):
            hits.append(i)
    return hits


# --------------------------------------------------------------------------
# locating
# --------------------------------------------------------------------------


def locate_anchor(blob: bytes, body_hex: str) -> tuple[int | None, str]:
    body = bytes.fromhex(body_hex)
    for start, length in [(0, 220), (0, 128), (0, 96)]:
        masked = mask_bytes(body[start : start + length])
        if fixed_count(masked) < 40:
            continue
        hits = find_all(blob, masked, cap=4)
        if len(hits) == 1:
            return hits[0], f"window[{start}:{start + length}] unique"
    return None, "no unique window hit"




def context_score(blob: bytes, at_call: int, before_hex: str, after_hex: str) -> float:
    """Fraction of *fixed* (non-RIP-relative) context bytes matching."""
    before, after = bytes.fromhex(before_hex), bytes.fromhex(after_hex)
    masked = mask_bytes(before + b"\xe8\x00\x00\x00\x00" + after)
    base = at_call - len(before)
    if base < 0 or base + len(masked) > len(blob):
        return 0.0
    fixed = total = 0
    for i, m in enumerate(masked):
        if m is None:
            continue
        total += 1
        if blob[base + i] == m:
            fixed += 1
    return fixed / total if total else 0.0


def locate_nops(
    blob: bytes, anchor: int, nop_specs: list[dict]
) -> tuple[dict[str, int], list[str]]:
    """Locate nop-call sites; verify each resolves to the anchor entry."""
    report: list[str] = []
    found: dict[str, int] = {}
    callers = callers_of(blob, anchor)
    report.append(f"anchor 0x{anchor:08x} has {len(callers)} callers")
    for spec in nop_specs:
        name = spec["name"]
        before, after = (
            bytes.fromhex(spec["context_before"]),
            bytes.fromhex(spec["context_after"]),
        )
        hit = None
        for pre, post in NOP_WINDOWS:
            # e8 opcode stays fixed; mask_bytes wildcards only its rel32.
            pat = mask_bytes(before[pre:] + b"\xe8\x00\x00\x00\x00" + after[:post])
            hits = [h + len(before[pre:]) for h in find_all(blob, pat, cap=6)]
            hits = [h for h in hits if blob[h] == 0xE8]
            if len(hits) == 1:
                hit = hits[0]
                report.append(f"{name}: direct window({pre}:+{post}) -> 0x{hit:08x}")
                break
        if hit is None:
            scored = sorted(
                (
                    (
                        context_score(
                            blob, c, spec["context_before"], spec["context_after"]
                        ),
                        c,
                    )
                    for c in callers
                ),
                reverse=True,
            )
            top = scored[:4]
            log(
                f"[nop:{name}] fallback scores "
                + ", ".join(f"0x{c:08x}={s:.3f}" for s, c in top)
            )
            report.append(f"{name}: fallback, best 0x{top[0][1]:08x}={top[0][0]:.3f}")
            if top and top[0][0] >= 0.90 and top[0][1] not in found.values():
                hit = top[0][1]
        if hit is None:
            raise SystemExit(f"FAILED to locate nop site {name}")
        rel = struct.unpack_from("<i", blob, hit + 1)[0]
        if hit + 5 + rel != anchor:
            raise SystemExit(
                f"nop site {name} @0x{hit:08x} calls 0x{hit + 5 + rel:08x}, "
                f"not anchor 0x{anchor:08x}"
            )
        report.append(f"{name}: 0x{hit:08x} calls anchor OK")
        found[name] = hit
    if len(set(found.values())) != len(found):
        raise SystemExit(f"nop sites collided: {found}")
    return found, report


# --------------------------------------------------------------------------
# tarball handling
# --------------------------------------------------------------------------


def fetch_tarball(url_or_path: str, version: str) -> tuple[bytes, str, str]:
    """Return (binary_bytes, sha256hex, sha256nix32)."""
    if os.path.isfile(url_or_path):
        log(f"[dl] using local file {url_or_path}")
        with open(url_or_path, "rb") as f:
            raw = f.read()
        url = url_or_path
    else:
        os.makedirs(CACHE_DIR, exist_ok=True)
        cached = os.path.join(
            CACHE_DIR, os.path.basename(url_or_path) or f"sublime_text_build_{version}.tar.xz"
        )
        if os.path.isfile(cached):
            log(f"[dl] using cached {cached}")
            with open(cached, "rb") as f:
                raw = f.read()
        else:
            log(f"[dl] downloading {url_or_path}")
            with urllib.request.urlopen(url_or_path, timeout=300) as r:
                raw = r.read()
            with open(cached, "wb") as f:
                f.write(raw)
        url = url_or_path
    digest = hashlib.sha256(raw).hexdigest()
    log(f"[dl] sha256: {digest}")
    for member_name in ("sublime_text/sublime_text", "./sublime_text/sublime_text"):
        try:
            import io

            with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
                m = tf.getmember(member_name)
                with tf.extractfile(m) as f:
                    return f.read(), digest, url
        except KeyError:
            continue
    raise SystemExit("sublime_text binary not found in tarball")


def nix32(hex_digest: str) -> str:
    out = subprocess.run(
        [
            "nix",
            "hash",
            "convert",
            "--to",
            "nix32",
            "--hash-algo",
            "sha256",
            hex_digest,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if out.returncode != 0:
        raise SystemExit(f"nix hash convert failed: {out.stderr.strip()}")
    return out.stdout.strip()


# --------------------------------------------------------------------------
# ARM64 retargeting (same-arch, locator-based; see module docstring)
# --------------------------------------------------------------------------


def load_segments(data: bytes) -> list[tuple[int, int, int, int]]:
    """PT_LOAD segments as (file_offset, vaddr, filesz, flags)."""
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
    segs = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_offset, p_vaddr, _pa, p_filesz, _ms, _al = (
            struct.unpack_from("<IIQQQQQQ", data, off)
        )
        if p_type == 1:
            segs.append((p_offset, p_vaddr, p_filesz, p_flags))
    return segs


def _va_to_off(segs: list, va: int) -> int | None:
    for o, v, fs, _f in segs:
        if v <= va < v + fs:
            return o + (va - v)
    return None


def _off_to_va(segs: list, off: int) -> int | None:
    for o, v, fs, _f in segs:
        if o <= off < o + fs:
            return v + (off - o)
    return None


def _arm_fdes(path: str) -> list[tuple[int, int]]:
    """Function ranges from .eh_frame via readelf (deduped, sorted)."""
    try:
        out = subprocess.run(
            ["readelf", "--debug-dump=frames", path],
            capture_output=True,
            text=True,
            timeout=300,
            check=True,
        ).stdout
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"readelf --debug-dump=frames failed for {path}: {exc}")
    fdes = {
        (int(a, 16), int(b, 16))
        for a, b in re.findall(r"FDE .* pc=([0-9a-fx]+)\.\.([0-9a-fx]+)", out)
    }
    if not fdes:
        raise SystemExit(f"no FDE function ranges found in {path}")
    return sorted(fdes)


def _sx(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> (bits - 1) & 1 else value


def _arm_adrp(ins: int, pc: int) -> tuple[int, int] | None:
    if ins & 0x9F000000 != 0x90000000:
        return None
    imm = _sx(((ins >> 5) & 0x7FFFF) << 2 | ((ins >> 29) & 3), 21) << 12
    return ins & 31, (pc & ~0xFFF) + imm


def _arm_add_imm(ins: int) -> tuple[int, int, int] | None:
    """ADD (immediate), Rd/Rn/imm12; None for other encodings."""
    if (ins >> 24) & 0x1F != 0x11 or (ins >> 30) & 1 or (ins >> 22) & 3 > 1:
        return None
    shift = (ins >> 22) & 3
    return ins & 31, (ins >> 5) & 31, ((ins >> 10) & 0xFFF) << (shift * 12)


def _arm_movz(ins: int) -> tuple[int, int] | None:
    """MOVZ (the `mov reg, #imm` alias), Rd/value; None otherwise."""
    if (ins >> 23) & 0x3F != 0b100101 or (ins >> 29) & 3 != 0b10:
        return None
    return ins & 31, ((ins >> 5) & 0xFFFF) << (((ins >> 21) & 3) * 16)


def _arm_bl_target(ins: int, pc: int) -> int | None:
    if ins & 0xFC000000 != 0x94000000:
        return None
    return pc + (_sx(ins & 0x3FFFFFF, 26) << 2)


def _arm_string_at(blob: bytes, segs: list, va: int) -> str | None:
    off = _va_to_off(segs, va)
    if off is None:
        return None
    end = blob.find(b"\x00", off)
    if end < 0 or not 4 <= end - off <= 300:
        return None
    try:
        text = blob[off:end].decode()
    except UnicodeDecodeError:
        return None
    return text if all(c.isprintable() for c in text) else None


def _arm_wanted_strings(
    blob: bytes, segs: list, fdes: list, wanted: set
) -> dict[tuple[int, int], set]:
    """Per-function subset of `wanted` string xrefs (ADRP+ADD pairs)."""
    found: dict[tuple[int, int], set] = {}
    for a, b in fdes:
        if b - a > 30000:
            continue
        base = _va_to_off(segs, a)
        if base is None:
            continue
        regs: dict[int, int] = {}
        hits: set = set()
        age = 99
        for pc in range(a, b, 4):
            ins = struct.unpack_from("<I", blob, base + (pc - a))[0]
            page = _arm_adrp(ins, pc)
            if page is not None:
                regs[page[0]] = page[1]
                age = 0
                continue
            add = _arm_add_imm(ins)
            if add is not None and add[1] in regs and age <= 8:
                target = regs[add[1]] + add[2]
                text = _arm_string_at(blob, segs, target)
                if text in wanted:
                    hits.add(text)
                regs[add[0]] = target
            age += 1
            if age > 8:
                regs = {}
        if hits:
            found[(a, b)] = hits
    return found


def _locator_strings(spec: dict) -> list:
    return spec.get("locator_strings") or spec.get("arm_strings") or []


def _call_timeout(spec: dict) -> int | None:
    return spec.get("call_timeout", spec.get("arm_call_timeout"))


def _locate_entry_by_strings(
    func_strings: dict, spec: dict, label: str = ""
) -> tuple[tuple[int, int], list[str]]:
    name = spec["name"]
    strings = _locator_strings(spec)
    if not strings:
        raise SystemExit(f"{name}: reference patch has no locator_strings")
    scored = sorted(
        (
            (len(set(strings) & hits), rng)
            for rng, hits in func_strings.items()
            if set(strings) & hits
        ),
        reverse=True,
    )
    if not scored or scored[0][0] < 2:
        raise SystemExit(f"{name}: no function matches >=2 locator strings {strings}")
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        raise SystemExit(
            f"{name}: ambiguous locator match "
            + ", ".join(f"0x{r[0]:x}(x{c})" for c, r in scored[:4])
        )
    top_count, (a, b) = scored[0]
    hits = func_strings[(a, b)]
    if strings[0] not in hits:
        raise SystemExit(
            f"{name}: best function 0x{a:08x} lacks primary string {strings[0]!r}"
        )
    if len(scored) > 1 and top_count - scored[1][0] < 1:
        raise SystemExit(f"{name}: locator match not unique")
    ev = [
        f"{label}{name}: 0x{a:08x}-0x{b:08x} size={b - a} "
        f"matched {sorted(set(strings) & hits)} next-best x{scored[1][0] if len(scored) > 1 else 0}"
    ]
    return (a, b), ev


def _arm_locate_entry(
    func_strings: dict, spec: dict
) -> tuple[tuple[int, int], list[str]]:
    return _locate_entry_by_strings(func_strings, spec, label="arm ")


def _x64_scan(
    blob: bytes, path: str, wanted: set, timeouts: set
) -> tuple[dict[tuple[int, int], set], list, list]:
    """Per-function string xrefs + timeout-call records for an x86-64 binary.

    Uses eh_frame ranges and RIP-relative operands (capstone). Returns
    ({range: wanted-strings}, [(timeout, call_pc, target_pc)], eh_frame
    ranges); the first two are empty when capstone is unavailable, so
    callers fall back to the masked-anchor path for nop sites (entry
    location then fails loudly).
    """
    segs = load_segments(blob)
    fdes = _arm_fdes(path)  # arch-agnostic eh_frame ranges (readelf)
    try:
        from capstone import CS_ARCH_X86, CS_MODE_64, Cs  # noqa: PLC0415
        from capstone.x86 import X86_OP_IMM, X86_OP_MEM, X86_OP_REG, X86_REG_RIP  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        log(f"[x64] capstone unavailable ({exc}); string location disabled")
        return {}, [], fdes
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    func_strings: dict[tuple[int, int], set] = {}
    records: list[tuple[int, int, int]] = []
    for a, b in fdes:
        if b - a > 30000:
            continue
        base = _va_to_off(segs, a)
        if base is None:
            continue
        hits: set = set()
        window: list = []
        for ins in md.disasm(blob[base : base + (b - a)], a):
            for op in ins.operands:
                if op.type == X86_OP_MEM and op.mem.base == X86_REG_RIP:
                    text = _arm_string_at(blob, segs, ins.address + ins.size + op.mem.disp)
                    if text in wanted:
                        hits.add(text)
            if (
                ins.mnemonic == "call"
                and ins.operands
                and ins.operands[0].type == X86_OP_IMM
            ):
                for pins in reversed(window):
                    if (
                        pins.mnemonic == "mov"
                        and len(pins.operands) == 2
                        and pins.operands[0].type == X86_OP_REG
                        and pins.reg_name(pins.operands[0].reg) == "edx"
                        and pins.operands[1].type == X86_OP_IMM
                    ):
                        if pins.operands[1].imm in timeouts:
                            records.append(
                                (pins.operands[1].imm, ins.address, ins.operands[0].imm)
                            )
                        break
            window.append(ins)
            del window[:-8]
        if hits:
            func_strings[(a, b)] = hits
    return func_strings, records, fdes


def _pair_from_records(records: list, timeouts: dict) -> tuple[dict, int] | None:
    """Unique (timeoutA, timeoutB) call pair to one target, <=0x100 apart."""
    by_timeout = {
        name: [(pc, t) for imm, pc, t in records if imm == timeout]
        for name, timeout in timeouts.items()
    }
    names = list(timeouts)
    pairs = []
    for i, name1 in enumerate(names):
        for pc1, t1 in by_timeout[name1]:
            for name2 in names[i + 1 :]:
                for pc2, t2 in by_timeout[name2]:
                    first, second = (
                        ((name1, pc1), (name2, pc2))
                        if pc1 < pc2
                        else ((name2, pc2), (name1, pc1))
                    )
                    if t1 == t2 and 0 < second[1] - first[1] <= 0x100:
                        pairs.append((first, second, t1))
    if len(pairs) != 1:
        return None
    (n1, pc1), (n2, pc2), anchor = pairs[0]
    return {n1: pc1, n2: pc2}, anchor


def _arm_locate_persistent(
    blob: bytes, segs: list, fdes: list, timeouts: dict
) -> tuple[dict[str, int], int, list[str]]:
    """The 5000ms/15000ms BL pair to one small anchor (see docstring)."""
    exec_segs = [s for s in segs if s[3] & 1]
    if not exec_segs:
        raise SystemExit("arm: no executable PT_LOAD segment")
    want = set(timeouts.values())
    records: list[tuple[int, int, int]] = []  # (timeout, bl_pc, target_pc)
    window: list[tuple[int, int]] = []
    for o, v, fs, _f in exec_segs:
        window = []
        for k in range(fs // 4):
            pc = v + k * 4
            ins = struct.unpack_from("<I", blob, o + k * 4)[0]
            target = _arm_bl_target(ins, pc)
            if target is not None:
                for _ppc, pins in reversed(window):
                    movz = _arm_movz(pins)
                    if movz is not None and movz[0] == 2:
                        if movz[1] in want:
                            records.append((movz[1], pc, target))
                        break
            window.append((pc, ins))
            del window[:-8]
    by_timeout = {name: [] for name in timeouts}
    pairs = []
    for name, timeout in timeouts.items():
        by_timeout[name] = [(pc, t) for imm, pc, t in records if imm == timeout]
    names = list(timeouts)
    for i, name1 in enumerate(names):
        for pc1, t1 in by_timeout[name1]:
            for name2 in names[i + 1 :]:
                for pc2, t2 in by_timeout[name2]:
                    first, second = (
                        ((name1, pc1), (name2, pc2))
                        if pc1 < pc2
                        else ((name2, pc2), (name1, pc1))
                    )
                    if t1 == t2 and 0 < second[1] - first[1] <= 0x100:
                        pairs.append((first, second, t1))
    if len(pairs) != 1:
        raise SystemExit(
            f"arm: expected exactly one persistent-check BL pair, found "
            f"{[(hex(p[0][1]), hex(p[1][1]), hex(p[2])) for p in pairs]}"
        )
    (n1, pc1), (n2, pc2), anchor = pairs[0]
    anchor_rng = next((r for r in fdes if r[0] <= anchor < r[1]), None)
    if anchor_rng is None or anchor_rng[1] - anchor_rng[0] > 256:
        raise SystemExit(
            f"arm: persistent anchor 0x{anchor:x} is not a small function "
            f"(range={anchor_rng})"
        )
    hits = {n1: pc1, n2: pc2}
    ev = [
        f"arm persistent pair: {n1}@0x{pc1:x} + {n2}@0x{pc2:x} -> "
        f"anchor 0x{anchor:x} (size {anchor_rng[1] - anchor_rng[0]})"
    ]
    return hits, anchor, ev


def build_arm_entry(ref: dict, ref_version: str, new_version: str, tarball: str) -> dict:
    """Retarget the aarch64-linux entry from `ref` to a new ARM tarball."""
    ref_arm = ref.get("arches", {}).get("aarch64-linux")
    if not ref_arm or not ref_arm.get("patches"):
        raise SystemExit(
            f"no aarch64-linux ARM reference entry in build {ref_version} "
            "in patches.json (cannot retarget ARM patches)"
        )
    blob, digest, url = fetch_tarball(tarball, new_version)
    if struct.unpack_from("<H", blob, 18)[0] != 183:
        raise SystemExit("arm tarball: sublime_text is not an AArch64 binary")
    segs = load_segments(blob)
    fdes = _arm_fdes(_write_temp(blob, f"{new_version}_arm64"))
    log(f"[elf] arm exec delta: +0x{exec_delta(blob):x}, {len(fdes)} functions")

    specs = ref_arm["patches"]
    timeouts = {
        p["name"]: _call_timeout(p) for p in specs if p["kind"] == "nop-call"
    }
    if any(v is None for v in timeouts.values()):
        raise SystemExit("arm: nop-call reference patches lack call_timeout")
    hits, anchor_va, ev = _arm_locate_persistent(blob, segs, fdes, timeouts)
    for line in ev:
        log(f"[nop] {line}")
    anchor_off = _va_to_off(segs, anchor_va)

    wanted = {s for p in specs for s in _locator_strings(p)}
    func_strings = _arm_wanted_strings(blob, segs, fdes, wanted)
    entry_ranges: dict[str, tuple[int, int]] = {}
    for spec in specs:
        if spec["kind"] != "entry-ret0":
            continue
        rng, ev = _arm_locate_entry(func_strings, spec)
        for line in ev:
            log(f"[entry:{spec['name']}] {line}")
        entry_ranges[spec["name"]] = rng

    anchor_rng = next(r for r in fdes if r[0] <= anchor_va < r[1])
    new_arm: dict = {
        "url": url
        if url.startswith("http")
        else f"https://download.sublimetext.com/sublime_text_build_{new_version}_arm64.tar.xz",
        "sha256hex": digest,
        "sha256": nix32(digest),
        "based_on": f"retargeted from {ref_version} aarch64-linux via gen_patches.py",
        "mapping": {
            "validation": [ref_arm["validation"]["offset"], f"0x{anchor_off:x}"]
        },
        "validation": {
            "offset": f"{anchor_off:08x}",
            "func_size": anchor_rng[1] - anchor_rng[0],
            "body": blob[anchor_off : anchor_off + (anchor_rng[1] - anchor_rng[0])].hex(),
        },
        "patches": [],
    }
    for spec in specs:
        name = spec["name"]
        if spec["kind"] == "nop-call":
            off = _va_to_off(segs, hits[name])
        else:
            off = _va_to_off(segs, entry_ranges[name][0])
        ln = spec["length"]
        new_arm["mapping"][name] = [f"0x{int(spec['offset'], 16):x}", f"0x{off:x}"]
        new_spec = dict(spec)
        new_spec["offset"] = f"{off:08x}"
        new_spec["original"] = blob[off : off + ln].hex()
        new_spec["comment"] = (
            f"retargeted from {ref_version} "
            f"0x{int(spec['offset'], 16):x} -> 0x{off:x}"
        )
        if spec["kind"] == "nop-call":
            new_spec["context_before"] = blob[off - 48 : off].hex()
            new_spec["context_after"] = blob[off + ln : off + ln + 16].hex()
        else:
            new_spec.pop("func_body", None)
            new_spec["func_size"] = entry_ranges[name][1] - entry_ranges[name][0]
        new_arm["patches"].append(new_spec)
    return new_arm


# --------------------------------------------------------------------------
# update command
# --------------------------------------------------------------------------


def _write_temp(blob: bytes, version: str) -> str:
    """Spill the binary to the cache dir so readelf can parse it by path."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"sublime_text_{version}")
    with open(path, "wb") as f:
        f.write(blob)
    return path


def cmd_update(args: argparse.Namespace) -> int:
    with open(args.json_path) as f:
        db = json.load(f)
    try:
        ref = db["versions"][args.ref_version]
    except KeyError:
        raise SystemExit(
            f"no entry for ref version {args.ref_version} in {args.json_path}"
        )

    if getattr(args, "arm_only", False):
        if not args.arm_tarball:
            raise SystemExit("--arm-only requires --arm-tarball")
        if args.new_version not in db["versions"]:
            raise SystemExit(
                f"--arm-only: no entry for build {args.new_version} in "
                f"{args.json_path}; run the x64 update first"
            )
        new_arm = build_arm_entry(
            ref, args.ref_version, args.new_version, args.arm_tarball
        )
        print("\n--- new aarch64-linux entry ---")
        print(json.dumps(new_arm, indent=2))
        if args.write:
            db["versions"][args.new_version].setdefault("arches", {})[
                "aarch64-linux"
            ] = new_arm
            with open(args.json_path, "w") as f:
                json.dump(db, f, indent=2)
                f.write("\n")
            log(f"[write] aarch64-linux entry {args.new_version} stored")
        return 0
    if not args.tarball:
        raise SystemExit("--tarball is required unless --arm-only is given")

    blob, digest, url = fetch_tarball(args.tarball, args.new_version)
    delta = exec_delta(blob)
    log(f"[elf] exec fileoff->vaddr delta: +0x{delta:x}")

    tmp_path = _write_temp(blob, args.new_version)
    # anchor first: nop sites must resolve to it
    anchor_body = ref["validation"]["body"]
    anchor, anchor_ev = locate_anchor(blob, anchor_body)
    if anchor is None:
        raise SystemExit(f"anchor not found: {anchor_ev}")
    log(f"[anchor] validation -> 0x{anchor:08x} ({anchor_ev})")

    new_entry: dict = {
        "build": args.new_version,
        "url": url
        if url.startswith("http")
        else f"https://download.sublimetext.com/sublime_text_build_{args.new_version}_x64.tar.xz",
        "sha256hex": digest,
        "sha256": nix32(digest),
        "based_on": f"retargeted from {args.ref_version} via gen_patches.py",
        "mapping": {},
        "validation": {},
        "patches": [],
    }

    # nop sites (need anchor). Primary: the 5000/15000 timeout call
    # pair (same scheme as ARM); fallback: masked-body anchor search.
    nop_specs = [p for p in ref["patches"] if p["kind"] == "nop-call"]
    timeouts = {
        p["name"]: _call_timeout(p) or (5000 if i == 0 else 15000)
        for i, p in enumerate(nop_specs)
    }
    entry_specs = [p for p in ref["patches"] if p["kind"] == "entry-ret0"]
    wanted = {s for p in entry_specs for s in _locator_strings(p)}
    x64_func_strings, x64_records, x64_fdes = _x64_scan(
        blob, tmp_path, wanted, set(timeouts.values())
    )
    pair = _pair_from_records(x64_records, timeouts)
    # pair anchor is a VA; masked anchor is a file offset -> compare in VA
    if pair is not None and pair[1] == anchor + delta:
        nop_hits = {
            n: pc - delta for n, pc in pair[0].items()
        }
        log(
            "[nop] timeout pair -> "
            + ", ".join(f"{n}@0x{o:08x}" for n, o in sorted(nop_hits.items()))
        )
    else:
        if pair is not None:
            log("[nop] timeout pair disagrees with masked anchor; falling back")
        nop_hits, nop_report = locate_nops(blob, anchor, nop_specs)
        for line in nop_report:
            log(f"[nop] {line}")

    # entry patches: string location only (same scheme as ARM);
    # _locate_entry_by_strings raises SystemExit if not uniquely matched
    entry_hits: dict[str, int] = {}
    entry_sizes: dict[str, int] = {}
    for spec in entry_specs:
        name = spec["name"]
        (a, b), ev = _locate_entry_by_strings(x64_func_strings, spec)
        entry = a - delta
        size = b - a
        # eh_frame may include a leading endbr64; adopt the entry after it.
        if blob[entry : entry + 4] == b"\xf3\x0f\x1e\xfa":
            entry += 4
            size -= 4
            ev.append(f"[entry:{name}] skipped leading endbr64")
        for line in ev:
            log(f"[entry:{name}] {line}")
        entry_hits[name] = entry
        entry_sizes[name] = size

    # build the new entry (snapshot pristine bytes as `original`)
    anchor_rng = next(
        (r for r in x64_fdes if r[0] <= anchor + delta < r[1]), None
    )
    vsize = (anchor_rng[1] - anchor_rng[0]) if anchor_rng else None
    new_entry["validation"] = {
        "offset": f"{anchor:08x}",
        "func_size": vsize,
        "body": blob[anchor : anchor + 220].hex(),
    }
    new_entry["mapping"]["validation"] = [
        ref["validation"]["offset"],
        f"0x{anchor:x}",
    ]
    for spec in ref["patches"]:
        name = spec["name"]
        off = nop_hits[name] if spec["kind"] == "nop-call" else entry_hits[name]
        ln = spec["length"]
        new_entry["mapping"][name] = [
            f"0x{int(spec['offset'], 16):x}",
            f"0x{off:x}",
        ]
        new_spec = dict(spec)
        new_spec["offset"] = f"{off:08x}"
        new_spec["original"] = blob[off : off + ln].hex()
        new_spec["comment"] = (
            f"retargeted from {args.ref_version} "
            f"0x{int(spec['offset'], 16):x} -> 0x{off:x}"
        )
        if spec["kind"] == "nop-call":
            new_spec["context_before"] = blob[off - 48 : off].hex()
            new_spec["context_after"] = blob[off + 5 : off + 21].hex()
        else:
            new_spec.pop("func_body", None)
            new_spec["func_size"] = entry_sizes[name]
        new_entry["patches"].append(new_spec)

    if getattr(args, "arm_tarball", None):
        # Same command, second arch: retarget ARM from the *reference*
        # version's ARM entry and attach it to the new x64 entry, so a
        # version bump never silently drops aarch64 support.
        new_entry["arches"] = {
            "aarch64-linux": build_arm_entry(
                ref, args.ref_version, args.new_version, args.arm_tarball
            )
        }

    print("\n--- new entry ---")
    print(json.dumps(new_entry, indent=2))
    print("\n--- xxd lines ---")
    for p in new_entry["patches"]:
        print(
            f"echo '{p['offset']}: {p['patched']}' | xxd -r - sublime_text   # {p['name']}"
        )
    for p in new_entry.get("arches", {}).get("aarch64-linux", {}).get(
        "patches", []
    ):
        print(
            f"echo '{p['offset']}: {p['patched']}' | xxd -r - sublime_text   # {p['name']} (aarch64-linux)"
        )
    print("\n--- default.nix ---")
    print(f'    buildVersion = "{args.new_version}";')
    print(f'      sha256 = "{new_entry["sha256"]}";')

    if args.write:
        if args.new_version in db["versions"] and not args.force:
            raise SystemExit(
                f"{args.new_version} already in {args.json_path} (use --force)"
            )
        db["versions"][args.new_version] = new_entry
        with open(args.json_path, "w") as f:
            json.dump(db, f, indent=2)
            f.write("\n")
        log(f"[write] entry {args.new_version} stored in {args.json_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("update", help="retarget patches to a new build")
    up.add_argument(
        "--ref-version", required=True, help="reference entry in patches.json"
    )
    up.add_argument("--new-version", required=True, help="new build number")
    up.add_argument(
        "--tarball", help="new x64 tarball URL or local path (not with --arm-only)"
    )
    up.add_argument(
        "--arm-tarball",
        help="new arm64 tarball URL or local path; retargets aarch64-linux too",
    )
    up.add_argument(
        "--arm-only",
        action="store_true",
        help="only retarget the aarch64-linux entry of --new-version",
    )
    up.add_argument("--json-path", default=DEFAULT_JSON)
    up.add_argument(
        "--write", action="store_true", help="store new entry in patches.json"
    )
    up.add_argument("--force", action="store_true", help="overwrite existing entry")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "update":
        return cmd_update(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
