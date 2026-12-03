#!/usr/bin/env python3
"""Package the pinned ESP32-C3 build; never connect to or flash hardware."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import struct
import subprocess


FQBN = "esp32:esp32:esp32c3:CDCOnBoot=cdc"
IMAGES = {
    "B1-Focuser.ino.bootloader.bin": 0x0000,
    "B1-Focuser.ino.partitions.bin": 0x8000,
    "boot_app0.bin": 0xE000,
    "B1-Focuser.ino.bin": 0x10000,
}
DOCS = ("update-firmware.md", "known-issues.md", "usage.md", "protocol.md",
        "hardware.md", "manual-switch.md", "build.md")


def command(root, *args):
    return subprocess.check_output(args, cwd=root, text=True).strip()


def validate_build(build):
    options = json.loads((build / "build.options.json").read_text())
    if options.get("fqbn") != FQBN:
        raise ValueError("Unexpected FQBN; review the board and flash layout")
    tokens = shlex.split((build / "flash_args").read_text())
    # Accept only the core's flash settings and exact image/address pairs.
    if (len(tokens) != 14 or tokens[0] != "--flash-mode"
            or tokens[2] != "--flash-freq" or tokens[4] != "--flash-size"
            or tokens[1] not in ("dio", "qio", "dout", "qout")
            or tokens[3] not in ("40m", "80m") or tokens[5] != "4MB"):
        raise ValueError("Unexpected flash_args options; review before packaging")
    pairs = [(tokens[i + 1], int(tokens[i], 0)) for i in range(6, 14, 2)]
    if len(dict(pairs)) != 4 or dict(pairs) != IMAGES:
        raise ValueError("Unexpected flash image addresses or filenames")
    for name in IMAGES:
        if not (build / name).is_file() or (build / name).stat().st_size == 0:
            raise ValueError(f"Missing or empty firmware image: {name}")
    table = (build / "B1-Focuser.ino.partitions.bin").read_bytes()
    entries = []
    for offset in range(0, len(table) - 31, 32):
        magic, kind, subtype, start, size, label, flags = struct.unpack_from(
            "<HBBII16sI", table, offset)
        if magic != 0x50AA:
            break  # MD5 record / erased padding after partition entries
        entries.append((kind, subtype, start, size))
    if (1, 2, 0x9000, 0x5000) not in entries:
        raise ValueError("Expected NVS at 0x9000..0xdfff; review partition layout")
    app = [p for p in entries if p[:3] == (0, 0x10, 0x10000)]
    if len(app) != 1 or app[0][3] > 0x3F0000:
        raise ValueError("Expected app0 partition at 0x10000")
    limits = {"B1-Focuser.ino.bootloader.bin": 0x8000,
              "B1-Focuser.ino.partitions.bin": 0x1000,
              "boot_app0.bin": 0x2000, "B1-Focuser.ino.bin": app[0][3]}
    for name, limit in limits.items():
        # Flash erases complete 4 KiB sectors. No image may spill into NVS
        # or the next partition even if its final sector is only partly used.
        size = (build / name).stat().st_size
        if ((size + 4095) // 4096) * 4096 > limit:
            raise ValueError(f"Image exceeds its permitted flash region: {name}")


def package(root, metadata):
    build = root / "build"
    validate_build(build)
    output = build / "firmware-package"
    # Build directory is disposable; remove stale package members on every run.
    if output.exists():
        shutil.rmtree(output)
    output.mkdir()
    for name in (*IMAGES, "flash_args"):
        shutil.copyfile(build / name, output / name)
    for name in DOCS:
        (output / "docs").mkdir(exist_ok=True)
        shutil.copyfile(root / "docs" / name, output / "docs" / name)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(root / name, output / name)
    shutil.copytree(root / "licenses", output / "licenses")
    (output / "README.txt").write_text(
        "B1-Focuser / ESP32-C3 native USB / SV48P\n"
        "Start with docs/update-firmware.md BEFORE connecting the motor.\n"
        "Verify SHA256SUMS; preserve a full flash backup and position/mode.\n"
        "No merged image: it would overwrite NVS between flash regions.\n"
        "build-info.json identifies the exact source and tools.\n", encoding="utf-8")
    (output / "build-info.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    files = sorted(p for p in output.rglob("*") if p.is_file())
    (output / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(output).as_posix()}\n"
        for p in files), encoding="utf-8")
    return output


def main():
    root = Path(__file__).resolve().parents[1]
    commit = command(root, "git", "rev-parse", "HEAD")
    properties = dict(line.split("=", 1) for line in command(
        root, "arduino-cli", "compile", "--fqbn", FQBN,
        "--show-properties=expanded", "firmware/B1-Focuser").splitlines() if "=" in line)
    cores = json.loads(command(root, "arduino-cli", "core", "list", "--format", "json"))
    libraries = json.loads(command(root, "arduino-cli", "lib", "list", "--format", "json"))
    metadata = {
        "schema_version": 1,
        "commit": commit,
        "source_dirty": bool(command(root, "git", "status", "--porcelain",
                                     "--untracked-files=normal")),
        "source_url": f"https://github.com/B1-Mordred/B1-Focuser/tree/{commit}",
        "fqbn": FQBN,
        "images": {name: hex(address) for name, address in IMAGES.items()},
        "arduino_cli": json.loads(command(root, "arduino-cli", "version", "--format", "json")),
        "installed_cores": [{"id": core["id"], "version": core["installed_version"]}
                            for core in cores["platforms"] if core.get("installed_version")],
        "installed_libraries": [{"name": entry["library"]["name"],
                                 "version": entry["library"]["version"]}
                                for entry in libraries["installed_libraries"]],
        "firmware_compiler": command(root, str(Path(properties["compiler.path"]) /
                                              properties["compiler.cpp.cmd"]), "--version"),
        "esptool": command(root, str(Path(properties["tools.esptool_py.path"]) /
                                    properties["tools.esptool_py.cmd"]), "version"),
        "python": platform.python_version(),
        "host_compiler": command(root, "g++", "--version"),
        "runner_os": os.environ.get("ImageOS", platform.system()),
        "runner_image_version": os.environ.get("ImageVersion", "local"),
        "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
        "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "workflow_event": os.environ.get("GITHUB_EVENT_NAME", "local"),
    }
    if os.environ.get("GITHUB_ACTIONS") == "true" and metadata["source_dirty"]:
        raise ValueError("CI source changed after checkout; refusing mislabeled package")
    print(package(root, metadata))


if __name__ == "__main__":
    main()
