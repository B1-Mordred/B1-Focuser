"""Packaging regressions using synthetic images; these are not firmware tests."""

import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "packager", Path(__file__).resolve().parents[1] / "scripts/package-firmware.py")
packager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packager)


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.build = self.root / "build"
        self.build.mkdir()
        (self.build / "build.options.json").write_text(json.dumps({"fqbn": packager.FQBN}))
        (self.build / "flash_args").write_text(
            "--flash-mode dio --flash-freq 80m --flash-size 4MB\n" +
            "".join(f"{hex(addr)} {name}\n" for name, addr in packager.IMAGES.items()))
        for name in packager.IMAGES:
            (self.build / name).write_bytes(b"synthetic-image")
        table = b"".join(struct.pack("<HBBII16sI", 0x50AA, kind, subtype, addr, size, label, 0)
                         for kind, subtype, addr, size, label in (
                             (1, 2, 0x9000, 0x5000, b"nvs"),
                             (0, 0x10, 0x10000, 0x140000, b"app0")))
        (self.build / "B1-Focuser.ino.partitions.bin").write_bytes(table)
        (self.root / "docs").mkdir()
        for name in packager.DOCS:
            (self.root / "docs" / name).write_text(name)
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            (self.root / name).write_text(name)
        (self.root / "licenses").mkdir()
        (self.root / "licenses/upstream.txt").write_text("license")

    def test_complete_reproducible_package_and_no_merged_image(self):
        (self.build / "B1-Focuser.ino.merged.bin").write_bytes(b"must-not-ship")
        out = packager.package(self.root, {"commit": "a" * 40})
        sums = (out / "SHA256SUMS").read_bytes()
        for line in sums.decode().splitlines():
            checksum, name = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), checksum)
        self.assertFalse(any(out.glob("*.merged.bin")))
        self.assertEqual(json.loads((out / "build-info.json").read_text())["commit"], "a" * 40)
        (out / "stale.bin").write_bytes(b"old")
        packager.package(self.root, {"commit": "a" * 40})
        self.assertFalse((out / "stale.bin").exists())
        self.assertEqual((out / "SHA256SUMS").read_bytes(), sums)

    def test_missing_or_empty_image_fails(self):
        image = self.build / "boot_app0.bin"
        image.unlink()
        with self.assertRaises(ValueError):
            packager.package(self.root, {})
        image.write_bytes(b"")
        with self.assertRaises(ValueError):
            packager.package(self.root, {})

    def test_rejects_wrong_board(self):
        (self.build / "build.options.json").write_text('{"fqbn":"esp32:esp32:esp32"}')
        with self.assertRaises(ValueError):
            packager.package(self.root, {})

    def test_rejects_address_changes_and_erase_options(self):
        args = self.build / "flash_args"
        original = args.read_text()
        for invalid in (original.replace("0xe000", "0x9000"), original + " --erase-all",
                        original.replace("boot_app0.bin", "../boot_app0.bin")):
            args.write_text(invalid)
            with self.assertRaises(ValueError):
                packager.package(self.root, {})

    def test_rejects_nvs_layout_change(self):
        path = self.build / "B1-Focuser.ino.partitions.bin"
        data = bytearray(path.read_bytes())
        struct.pack_into("<I", data, 4, 0xA000)
        path.write_bytes(data)
        with self.assertRaises(ValueError):
            packager.package(self.root, {})

    def test_rejects_image_crossing_flash_region(self):
        for name, size in (("B1-Focuser.ino.bootloader.bin", 0x8001),
                           ("boot_app0.bin", 0x2001), ("B1-Focuser.ino.bin", 0x140001)):
            image = self.build / name
            old = image.read_bytes()
            image.write_bytes(b"x" * size)
            with self.assertRaises(ValueError):
                packager.package(self.root, {})
            image.write_bytes(old)


if __name__ == "__main__":
    unittest.main()
