# SPDX-License-Identifier: Apache-2.0
"""Foreground-only, fail-closed check of one verified build and its lab captures."""
from datetime import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "m7/lab"))
from timing import load as read_uart

VARIANTS = ("c", "rust")
REQUIRED = {"pins-and-device-inventory", "rust-kernel-properties", "abi-map-and-footprint",
            "two-clean-builds", "arm-rtc-conversions", "peer-image", "common-bootloader",
            "bench-abi-and-inputs"}
REQUIRED.update(f"{v}-{step}" for v in VARIANTS for step in
                ("build", "image", "nimble", "bleprph-att", "radio-observation", "bench-image", "bench-workload"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text())


def image_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_hash(root):
    """Hash tracked build inputs by content. Locked checkouts can be absent on the release host."""
    paths = [root / p for p in ("dependencies.json", "project.yml", "rust-toolchain.toml",
             "toolchain.lock.json", "rust/Cargo.toml", "rust/Cargo.lock")]
    for directory in ("abi", "apps", "m7", "rust/src", "rust/native", "scripts", "targets", "variants"):
        paths.extend(p for p in (root / directory).rglob("*") if
                     "__pycache__" not in p.parts and (p.is_symlink() or p.is_file()))
    digest = hashlib.sha256()
    for path in sorted(paths):
        contents = os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
        digest.update(os.fsencode(path.relative_to(root)) + b"\0" + hashlib.sha256(contents).digest())
    return digest.hexdigest()


def check_software(root, report, ledger):
    require(ledger["status"] in ("PARTIAL", "PASS") and ledger["software_gate"] == "PASS",
            "software workflow did not complete successfully")
    started = datetime.fromisoformat(ledger["started"])
    finished = datetime.fromisoformat(ledger["finished"])
    require(started <= finished, "invalid workflow completion time")
    steps = ledger["steps"]
    require(REQUIRED <= set(steps) and all(s["status"] == "PASS" and
            started <= datetime.fromisoformat(s["started"]) <= datetime.fromisoformat(s["finished"]) <= finished
            for s in steps.values()),
            "missing or unsuccessful software steps")
    require(ledger["source_sha256"] == source_hash(root), "verified source and current checkout differ")
    for variant in VARIANTS:
        for kind, directory in (("production", report), ("benchmark", report/"bench")):
            image = directory/"builds"/variant/"bleprph/bleprph.img"
            require(image_hash(image) == ledger["images"][variant][kind],
                    f"{variant} {kind} firmware differs from verified build")
        rebuilt = read_json(report/"rebuild.json")[variant]["img_sha256"]
        require(rebuilt == ledger["images"][variant]["production"], f"{variant} rebuild hash mismatch")


def check_model(ledger):
    issues = []
    for variant in VARIANTS:
        result = ledger["model_gatt"][variant]
        if result["status"] != "PASS" or result["errors"]:
            issues.append(f"{variant} {result['status']} (errors {result['errors']})")
    require(not issues, "model GATT: " + ", ".join(issues))


def peer_capture(path, variant, image):
    """Consume events in producer order, including post-disconnect rediscovery."""
    rows = iter(json.loads(line) for line in path.read_text().splitlines())
    def event(name, cycle=None):
        row = next(rows, {})
        require(row.get("event") == name and (cycle is None or row.get("cycle") == cycle),
                f"{variant} expected {name} for cycle {cycle}")
        return row

    start = event("start")
    board, peer = start["board"], start["peer"]
    require(isinstance(board, str) and board.strip() and isinstance(peer, str) and peer.strip(),
            f"{variant} missing physical board or peer ID")
    require(start["variant"] == variant and start["image_sha256"] == image, f"{variant} wrong production image")
    require(isinstance(start["seconds"], int) and start["seconds"] >= 1800, f"{variant} soak below 30 minutes")
    def advertisement():
        row = event("advertisement")
        require(row["address"].lower() == start["address"].lower() and
                "00001811-0000-1000-8000-00805f9b34fb" in row["services"], f"{variant} wrong advertisement")
    for cycle in (0, 1):
        advertisement()
        event("connected", cycle)
        access = event("gatt_read_write", cycle)
        require(bytes.fromhex(access["version"]).rstrip(b"\0") == b"1.0.0" and
                len(bytes.fromhex(access["encrypted_read"])) == 4 and len(bytes.fromhex(access["written"])) == 1,
                f"{variant} incomplete GATT capture")
        count = 0
        last_elapsed = 0.0
        for row in rows:
            if row.get("event") != "notification":
                break
            seq = count % 256
            frame = bytes.fromhex(row["data"])
            require(len(frame) > 8 and row["cycle"] == cycle and row["seq"] == seq and
                    struct.unpack(">BBHHBB", frame[:8]) == (3, 0, len(frame)-8, 0, seq, 0),
                    f"{variant} invalid SMP notification")
            # The pinned OS echo encodes a one-pair CBOR map {"r":"m7xx"}.
            pair = b"\x61r\x64" + f"m7{seq:02x}".encode("ascii")
            require(frame[8:] in (b"\xbf" + pair + b"\xff", b"\xa1" + pair), f"{variant} wrong echo payload")
            require(math.isfinite(row["elapsed"]) and row["elapsed"] >= last_elapsed, "invalid notification time")
            last_elapsed = row["elapsed"]
            count += 1
        else:
            raise ValueError(f"{variant} incomplete notification/soak capture")
        require(row.get("event") == "soak" and row.get("cycle") == cycle and
                count >= (2 if cycle else 1) and math.isfinite(row["elapsed"]) and
                row["elapsed"] >= last_elapsed >= (start["seconds"] if cycle else 0), f"{variant} incomplete connected soak")
        event("disconnected", cycle)
    advertisement()
    event("PASS")
    require(next(rows, None) is None, f"{variant} unexpected events after completion")
    return board, peer, start["seconds"]


def check_board(folder, images):
    require(folder is not None and folder.is_dir(), "physical evidence directory missing")
    timing = read_json(folder/"timing.json")
    require(isinstance(timing["workload"], str) and timing["workload"].strip(), "missing timing workload")
    devices = []
    for variant in VARIANTS:
        devices.append(peer_capture(folder/f"{variant}-peer.jsonl", variant, images[variant]["production"]))
        console = (folder/f"{variant}-peripheral-uart.log").read_text()
        require("registered service 59462f12" in console and console.count("connection established; status=0") >= 2
                and "disconnect; reason=" in console, f"{variant} missing peripheral UART integration evidence")
        raw = folder/f"{variant}-bench-uart.log"
        observed = read_uart(raw)
        expected = dict(observed, image_sha256=images[variant]["benchmark"])
        require(timing[variant] == expected, f"{variant} raw UART or benchmark image mismatch")
        for stack in observed["stacks_bytes"].values():
            require(0 <= stack["used"] <= stack["capacity"] and stack["capacity"] > 0, "invalid task stack usage")
        for pool in observed["pools"].values():
            require(0 <= pool["min_free"] <= pool["free"] <= pool["capacity"], "invalid pool usage")
    require(devices[0] == devices[1] and timing["board_id"] == devices[0][0],
            "physical board, peer or soak settings differ")


def evaluate(root, report, folder):
    ledger = read_json(report/"verification.json")
    checks = {}
    for name, check in (("software", lambda: check_software(root, report, ledger)),
                        ("model_gatt", lambda: check_model(ledger)),
                        ("physical", lambda: check_board(folder, ledger["images"]))):
        try:
            check()
            checks[name] = {"status": "PASS"}
        except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError, struct.error) as exc:
            checks[name] = {"status": "FAIL", "reason": str(exc)}
    return {"status": "PASS" if all(c["status"] == "PASS" for c in checks.values()) else "BLOCKED",
            "checks": checks}


def release(root, report, folder):
    try:
        with (report/".verify.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            result = evaluate(root, report, folder)
    except BlockingIOError:
        result = {"status": "BLOCKED", "reason": "software verification is running"}
    except (OSError, ValueError, TypeError) as exc:
        result = {"status": "BLOCKED", "reason": str(exc)}
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASS" else 1
