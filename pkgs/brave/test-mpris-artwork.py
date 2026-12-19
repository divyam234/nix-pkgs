import contextlib
import io
import runpy
import struct
import tempfile
import unittest
from pathlib import Path


patch_artwork = runpy.run_path(str(Path(__file__).with_name("patch-mpris-artwork.py")))["patch_artwork"]


def executable(machine, code):
    data = bytearray(1024)
    data[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", data, 18, machine)
    struct.pack_into("<Q", data, 40, 512)
    struct.pack_into("<HHH", data, 58, 64, 3, 2)
    data[64 : 64 + len(code)] = code
    names = b"\0.text\0.shstrtab\0"
    data[400 : 400 + len(names)] = names
    struct.pack_into("<I", data, 576, 1)
    struct.pack_into("<QQ", data, 600, 64, len(code))
    struct.pack_into("<I", data, 640, 7)
    struct.pack_into("<QQ", data, 664, 400, len(names))
    return data


class ArtworkPatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "brave"
        self.arm = bytes.fromhex("e00314aa e1031f2a e2088052 c3128052 00000094")
        self.x86 = bytes.fromhex("4c89ff 31f6 ba47000000 b996000000 4d89f0 e800000000")

    def run_patch(self, check=False):
        with contextlib.redirect_stdout(io.StringIO()):
            patch_artwork(self.path, check)

    def test_only_the_artwork_immediate_changes_on_both_architectures(self):
        for machine, code, offset, replacement in [
            (183, self.arm, 12, bytes.fromhex("03408052")),
            (62, self.x86, 11, bytes.fromhex("00020000")),
        ]:
            with self.subTest(machine=machine):
                original = executable(machine, code)
                self.path.write_bytes(original)
                with self.assertRaises(ValueError):
                    self.run_patch(check=True)
                self.run_patch()
                expected = original.copy()
                expected[64 + offset : 68 + offset] = replacement
                self.assertEqual(self.path.read_bytes(), expected)
                self.run_patch(check=True)
                self.assertEqual(self.path.read_bytes(), expected)
                with self.assertRaises(ValueError):
                    self.run_patch()
                self.assertEqual(self.path.read_bytes(), expected)

    def test_ambiguous_or_unrecognized_binaries_are_not_modified(self):
        for machine, code in [
            (183, b"\0" * 24),
            (183, self.arm * 2),
            (183, self.arm[:-4] + b"\0" * 4),
            (62, self.x86 * 2),
            (62, self.x86[:-5] + b"\0" * 5),
            (243, self.arm),
        ]:
            with self.subTest(machine=machine, code=code):
                original = executable(machine, code)
                self.path.write_bytes(original)
                with self.assertRaises(ValueError):
                    self.run_patch()
                self.assertEqual(self.path.read_bytes(), original)

    def test_register_allocation_and_instruction_location_can_change(self):
        for machine, code, offset, replacement in [
            # Different source registers and call displacement from the fixtures above.
            (
                183,
                bytes.fromhex("e00313aa") + self.arm[4:-4] + bytes.fromhex("12345694"),
                12,
                bytes.fromhex("03408052"),
            ),
            (
                62,
                bytes.fromhex("4889df") + self.x86[3:15] + bytes.fromhex("4989d8 e812345678"),
                11,
                bytes.fromhex("00020000"),
            ),
        ]:
            with self.subTest(machine=machine):
                code = b"\0" * 32 + code
                original = executable(machine, code)
                self.path.write_bytes(original)
                self.run_patch()
                expected = original.copy()
                expected[96 + offset : 100 + offset] = replacement
                self.assertEqual(self.path.read_bytes(), expected)
                self.run_patch(check=True)

    def test_matching_bytes_outside_text_are_not_patched(self):
        original = executable(183, b"\0" * 24)
        original[256 : 256 + len(self.arm)] = self.arm
        self.path.write_bytes(original)
        with self.assertRaises(ValueError):
            self.run_patch()
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
