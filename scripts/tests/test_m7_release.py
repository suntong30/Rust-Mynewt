# SPDX-License-Identifier: Apache-2.0
"""Synthetic parser fixtures in a temporary directory. These are never board results."""
import contextlib
import fcntl
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import m7_release as gate


def write_json(path, value):
    path.write_text(json.dumps(value))


class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root/"report"
        self.board = self.root/"test-fixtures"
        self.board.mkdir()
        for name in ("dependencies.json", "project.yml", "rust-toolchain.toml", "toolchain.lock.json",
                     "rust/Cargo.toml", "rust/Cargo.lock"):
            path = self.root/name
            path.parent.mkdir(exist_ok=True)
            path.write_text("test input")
        images = {}
        timing = {"board_id": "test-board", "workload": "test advertising"}
        for v in gate.VARIANTS:
            images[v] = {}
            for kind, dest in (("production", self.report), ("benchmark", self.report/"bench")):
                path = dest/"builds"/v/"bleprph/bleprph.img"
                path.parent.mkdir(parents=True)
                path.write_bytes((v+kind).encode())
                images[v][kind] = gate.image_hash(path)
            self.peer(v, images[v]["production"])
            (self.board/f"{v}-peripheral-uart.log").write_text("registered service 59462f12\n"
                "connection established; status=0\ndisconnect; reason=531\nconnection established; status=0\n")
            uart = self.board/f"{v}-bench-uart.log"
            uart.write_text("1 M7 BEGIN 1024\n"+"".join(f"2 M7 S {i} 3 4 1 1\n" for i in range(1024))+
                            "3 M7 STACK idle 20 256\n4 M7 POOL fixture 64 8 6 5\n5 M7 END\n")
            timing[v] = dict(gate.read_uart(uart), image_sha256=images[v]["benchmark"])
        write_json(self.board/"timing.json", timing)
        write_json(self.report/"rebuild.json", {v:{"img_sha256":d["production"]} for v,d in images.items()})
        self.ledger = dict(status="PARTIAL", software_gate="PASS", started="2025-01-01T00:00:00+00:00",
            finished="2025-01-01T00:01:00+00:00", source_sha256=gate.source_hash(self.root),
            images=images, steps={s:{"status":"PASS","started":"2025-01-01T00:00:01+00:00",
                "finished":"2025-01-01T00:00:59+00:00"} for s in gate.REQUIRED},
            model_gatt={v:{"status":"PASS","errors":[]} for v in gate.VARIANTS})
        self.save()

    def peer(self, variant, image):
        address = "unit-fixture"
        adv = dict(event="advertisement", address=address, services=["00001811-0000-1000-8000-00805f9b34fb"])
        rows = [dict(event="start", board="test-board", peer="test-adapter", address=address, seconds=1800,
                     variant=variant, image_sha256=image)]
        for cycle in (0,1):
            rows.extend([adv,dict(event="connected",cycle=cycle),dict(event="gatt_read_write",cycle=cycle,
                         version=b"1.0.0".hex(),encrypted_read="01020304",written="7f")])
            for seq in range(cycle+1):
                body = b"\xbf\x61r\x64"+f"m7{seq:02x}".encode()+b"\xff"
                frame = struct.pack(">BBHHBB",3,0,len(body),0,seq,0)+body
                rows.append(dict(event="notification",cycle=cycle,seq=seq,data=frame.hex(),elapsed=seq*1800))
            rows.extend([dict(event="soak",cycle=cycle,elapsed=cycle*1800),dict(event="disconnected",cycle=cycle)])
        rows.extend([adv,dict(event="PASS")])
        (self.board/f"{variant}-peer.jsonl").write_text("\n".join(map(json.dumps,rows))+"\n")

    def save(self):
        write_json(self.report/"verification.json",self.ledger)

    def outcome(self, folder=True):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = gate.release(self.root,self.report,self.board if folder else None)
        return code,json.loads(output.getvalue())["status"]

    def test_complete_matching_capture(self):
        self.assertEqual(self.outcome(), (0,"PASS"))

    def test_missing_board_even_if_ledger_says_pass(self):
        self.ledger["status"] = "PASS"
        self.save()
        self.assertEqual(self.outcome(False), (1,"BLOCKED"))

    def test_model_failure_unobserved_and_partial_run(self):
        for status in ("FAIL","NOT OBSERVED"):
            self.ledger["model_gatt"]["rust"] = dict(status=status,errors=["7"])
            self.save()
            self.assertEqual(self.outcome(), (1,"BLOCKED"))
        self.ledger["model_gatt"]["rust"] = dict(status="PASS",errors=[])
        for status in ("RUNNING","FAIL","NOT RUN"):
            self.ledger["status"] = status
            self.save()
            self.assertEqual(self.outcome(), (1,"BLOCKED"))

    def test_missing_steps_and_stale_source(self):
        saved = self.ledger["steps"].pop("rust-kernel-properties")
        self.save()
        self.assertEqual(self.outcome(), (1,"BLOCKED"))
        self.ledger["steps"]["rust-kernel-properties"] = saved
        self.save()
        (self.root/"rust/Cargo.toml").write_text("different checkout")
        self.assertEqual(self.outcome(), (1,"BLOCKED"))

    def test_wrong_binary_or_raw_uart(self):
        path = self.report/"builds/c/bleprph/bleprph.img"
        data = path.read_bytes()
        path.write_bytes(b"wrong build")
        self.assertEqual(self.outcome(), (1,"BLOCKED"))
        path.write_bytes(data)
        uart = self.board/"rust-bench-uart.log"
        uart.write_text(uart.read_text().replace("2 M7 S 32 3 4 1 1\n",""))
        self.assertEqual(self.outcome(), (1,"BLOCKED"))

    def test_timing_image_board_and_peripheral_capture(self):
        file = self.board/"timing.json"
        data = json.loads(file.read_text())
        old = data["c"]["image_sha256"]
        data["c"]["image_sha256"] = data["rust"]["image_sha256"]
        write_json(file,data)
        self.assertEqual(self.outcome(), (1,"BLOCKED"))
        data["c"]["image_sha256"] = old
        data["board_id"] = "other-DK"
        write_json(file,data)
        self.assertEqual(self.outcome(), (1,"BLOCKED"))
        data["board_id"] = "test-board"
        write_json(file,data)
        (self.board/"c-peripheral-uart.log").unlink()
        self.assertEqual(self.outcome(), (1,"BLOCKED"))

    def test_mismatched_board_peer_echo_or_soak(self):
        path = self.board/"rust-peer.jsonl"
        original=path.read_text()
        for before,after in (("test-board","other board"),("test-adapter","other peer"),
                ("6d373030ff","6d373031ff"),('"elapsed": 1800','"elapsed": 1'),
                ('"event": "gatt_read_write"','"event": "failed"')):
            self.assertIn(before,original)
            path.write_text(original.replace(before,after))
            self.assertEqual(self.outcome(), (1,"BLOCKED"), before)

    def test_corrupt_ledger_and_running_worker(self):
        with (self.report/".verify.lock").open("a") as active:
            fcntl.flock(active, fcntl.LOCK_EX)
            self.assertEqual(self.outcome(), (1,"BLOCKED"))
        (self.report/"verification.json").write_text("{")
        self.assertEqual(self.outcome(), (1,"BLOCKED"))

    def test_background_cannot_authorize_release(self):
        result = subprocess.run([sys.executable,str(SCRIPTS/"m7_verify.py"),"--background","--release"],
                                capture_output=True)
        self.assertEqual(result.returncode,2)
