#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the M7 software gates and leave durable status and results if the shell exits."""
import fcntl
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import traceback
from datetime import datetime, timezone

os.environ["MYNEWT_KERNEL_STAGE"] = "core"
from audit import input_sections, output, require, sha, symbols
from common import LOCK, ROOT, link, repositories
from bootstrap import prepare
from doctor import first, linker
from m7 import REPORT, VARIANTS, WORK, command, newt, view
from m7_compare import compare, elf_for, save
from m7_radio import benchmark_workload, radio
from m7_clock import clock_test
from m7_release import release, source_hash


def now():
    return datetime.now(timezone.utc).isoformat()


def devices():
    usb = []
    for device in sorted(Path("/sys/bus/usb/devices").glob("*")):
        if (device/"idVendor").exists():
            def field(name):
                p = device/name
                return p.read_text().strip() if p.is_file() else None
            usb.append(dict(product=field("product"), vendor=field("idVendor"), pid=field("idProduct")))
    return dict(usb=usb, serial=sorted(str(p) for pat in ("ttyACM*", "ttyUSB*", "serial/by-id/*")
                for p in Path("/dev").glob(pat)), hci=sorted(str(p) for p in Path("/sys/class/bluetooth").glob("hci*")),
                tools={p:shutil.which(p) for p in ("nrfutil","nrfjprog","JLinkExe","bluetoothctl","btmgmt","btmon")},
                board_id=None, peer_id=None, hardware_runs=[], latency_samples=0)


def native_test(v, work, package, target, label):
    base = work/"bin/targets/unittest"/target
    if v == "rust":
        for f in base.glob("app/**/*.elf.cmd"):
            f.unlink()  # Newt's cached unittest path otherwise skips the Cargo link hook.
    flags = []
    if label == "bleprph-att":
        link(work/"native-att.overlay.yml",ROOT/"m7/native-att.overlay.yml")
        flags = ["--overlay","native-att.overlay.yml"]
    command(work, ["newt","-j","6",*flags,"test",package], v+"-"+label+"-test")
    elf, = base.glob("app/**/*.elf")
    with tempfile.TemporaryDirectory() as scratch:
        command(Path(scratch), [str(elf)], v+"-"+label+"-cases")
    log = (REPORT/"logs"/(v+"-"+label+"-cases.log")).read_text()
    cases = re.findall(r"^\[pass\] (\w+/\w+)",log,re.M)
    require("[fail]" not in log.lower() and cases,"Missing "+label+" tests")
    archive, = base.glob("app/@apache-mynewt-core/kernel/os/*.a")
    members = output("ar","t",archive).splitlines()
    if v == "rust":
        require(sorted(members)==["os_arch.o","os_arch_stack_frame.o"], "Unexpected native C fallback")
    link_map = Path(str(elf)+".map").read_text()
    ranges = list(input_sections(link_map))
    final = symbols("nm",elf)
    owners = {}
    for sym in ("os_eventq_put","os_mbuf_append","os_memblock_get"):
        addr = final[sym][1]
        identity = {src for lo,hi,src,_ in ranges if lo <= addr < hi}
        require(len(identity)==1,"Ambiguous native "+sym)
        src = identity.pop()
        require(("librust_mynewt_kernel.a(" if v=="rust" else archive.name+"(") in src,
                "Unexpected native provider "+src)
        owners[sym] = src.split("/")[-1]
    if label == "bleprph-att":
        src, = base.glob("app/**/apps/bleprph/src/gatt_svr.o.cmd")
        require((work/src.read_text().splitlines()[-1]).resolve() ==
                ROOT/"repos/apache-mynewt-nimble/apps/bleprph/src/gatt_svr.c", "Wrong GATT callback source")
        require(any("integration_gatt_test.a(gatt_svr.o)" in origin and "gatt_svr_init" in names
                    for _,_,origin,names in ranges),"Original GATT server did not link")
    return dict(cases=cases, map_sha256=sha(link_map.encode()), kernel_members=members, providers=owners)


def main(background):
    REPORT.mkdir(parents=True, exist_ok=True)
    lock = (REPORT/".verify.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if background:
        (REPORT/"logs").mkdir(exist_ok=True)
        pid = os.fork()
        if pid:
            print(f"M7 PID {pid}, log {REPORT/'logs/background.log'}", flush=True)
            return 0
        os.setsid()
        with open(os.devnull) as inp, (REPORT/"logs/background.log").open("a", buffering=1) as log:
            os.dup2(inp.fileno(),0)
            os.dup2(log.fileno(),1)
            os.dup2(log.fileno(),2)
        (REPORT/"background.pid").write_text(str(os.getpid())+"\n")
    ledger = dict(pid=os.getpid(), started=now(), status="RUNNING", steps={}, hardware_gate="NOT RUN")
    def write():
        save(REPORT/"verification.tmp", ledger)
        (REPORT/"verification.tmp").replace(REPORT/"verification.json")
    def step(label, execute):
        ledger["steps"][label] = dict(status="RUNNING", started=now())
        write()
        try:
            value = execute()
            ledger["steps"][label].update(status="PASS", finished=now())
            print(now(), "PASS",label,flush=True)
            return value
        except Exception as error:
            ledger["steps"][label].update(status="FAIL",finished=now(),error=str(error))
            print(now(), "FAIL",label,flush=True)
            raise
        finally:
            write()
    write()
    try:
        ledger["source_sha256"] = source_hash(ROOT)
        def setup():
            for repo in repositories():
                prepare(*repo)
            for name,(url,rev) in LOCK["m7_repositories"].items():
                prepare(name, ROOT/"repos"/name, url, rev)
            save(REPORT/"hardware.json",devices())
            versions = dict(arm_gcc=first("arm-none-eabi-gcc","--version"), arm_linker=linker("arm-none-eabi-gcc"),
                            native_gcc=first("gcc","--version"), native_linker=linker("gcc"),
                            rustc=first("rustc","-V"),cargo=first("cargo","-V"),bindgen=first("bindgen","--version"))
            expected = json.loads((ROOT/"toolchain.lock.json").read_text())
            require(all(value==expected[key] for key,value in versions.items()), "Toolchain mismatch")
            versions["newt"] = first("newt","version")
            save(REPORT/"tools.json",versions)
        step("pins-and-device-inventory", setup)
        step("rust-kernel-properties",lambda:command(ROOT,["cargo","test","--locked","--offline",
             "--manifest-path","rust/Cargo.toml","--lib"],"rust-kernel-properties"))
        works = {v:view(v) for v in VARIANTS}
        for v, w in works.items():
            step(v+"-build",lambda: newt(w,["build","bleprph"],v+"-build"))
            step(v+"-image",lambda: newt(w,["create-image","bleprph","1.0.0"],v+"-image"))
        sizes = step("abi-map-and-footprint",lambda: compare(works,REPORT))
        def rebuild():
            matched = {}
            with tempfile.TemporaryDirectory(dir=WORK, prefix="fresh-") as scratch:
                for v in VARIANTS:
                    w = view(v,Path(scratch))
                    newt(w,["create-image","bleprph","1.0.0"],v+"-fresh")
                    elf = elf_for(w)
                    hashes = {"raw_sha256":sha(Path(str(elf)+".bin").read_bytes()),
                              "img_sha256":sha(elf.with_suffix(".img").read_bytes())}
                    require(all(hashes[k]==sizes[v][k] for k in hashes),v+" fresh image differs")
                    matched[v] = hashes
            save(REPORT/"rebuild.json",matched)
        step("two-clean-builds",rebuild)
        step("arm-rtc-conversions",lambda:clock_test(works,REPORT))
        native = {}
        for v,w in works.items():
            link(w/"integration/gatt_test",ROOT/"m7/gatt-test")
            native[v] = {}
            for label,pkg,target in (("nimble","@apache-mynewt-nimble/nimble/host/test","nimble_host_test"),
                                     ("bleprph-att","integration/gatt_test","integration_gatt_test")):
                native[v][label] = step(v+"-"+label,lambda:native_test(v,w,pkg,target,label))
        cases = {v:r["nimble"]["cases"] for v,r in native.items()}
        require(cases["c"] == cases["rust"] and len(set(cases["c"])) == len(cases["c"]) == 265 and
                len({x.split("/")[0] for x in cases["c"]})==37,"Pinned NimBLE case sequence differs")
        require(all(r["bleprph-att"]["cases"] == ["bleprph_native/bleprph_att_security"]
                    for r in native.values()), "Missing application ATT checks")
        save(REPORT/"native-cases.json",cases)
        save(REPORT/"native-ownership.json",native)
        peer = view("c",WORK/"peer")
        step("peer-image",lambda: newt(peer,["create-image","blecent","1.0.0"],"blecent-image"))
        step("common-bootloader",lambda:newt(works["c"],["build","boot"],"common-bootloader"))
        bootbin = elf_for(works["c"],"boot").with_suffix(".elf.bin")
        shutil.copyfile(bootbin,REPORT/"common-bootloader.bin")
        save(REPORT/"bootloader.json",dict(bytes=bootbin.stat().st_size,sha256=sha(bootbin.read_bytes()),
             installed_on_board=False, model_reset_vector=0))
        air = {}
        for v,w in works.items():
            air[v] = step(v+"-radio-observation",lambda:radio(v,w,peer,bootbin,REPORT))
            require(air[v]["boot_and_service_registration"] and air[v]["advertisements_with_name_and_ans"] and
                    air[v]["reconnect_both"],v+" model did not boot, advertise and reconnect")
        bench = {v:view(v,WORK/"bench") for v in VARIANTS}
        trials = {}
        for v,w in bench.items():
            link(w/"integration/bench",ROOT/"m7/bench")
            link(w/"bench.overlay.yml",ROOT/"m7/bench.overlay.yml")
            step(v+"-bench-image",lambda:newt(w,["create-image","bleprph","1.0.0"],v+"-bench",["bench.overlay.yml"]))
            trials[v] = step(v+"-bench-workload",lambda:benchmark_workload(v,w,bootbin,REPORT))
        save(REPORT/"bench-model.json",trials)
        measured_sizes = step("bench-abi-and-inputs",lambda:compare(bench,REPORT/"bench"))
        for v in VARIANTS:
            prod = symbols("arm-none-eabi-nm",elf_for(works[v]))
            measured = symbols("arm-none-eabi-nm",elf_for(bench[v]))
            require("m7_bench_init" not in prod and "m7_bench_init" in measured,"Benchmark isolation")
        ledger["model_gatt"] = {v:dict(status=r["service_discovery"],errors=r["central_discovery_errors"])
                                for v,r in air.items()}
        require(source_hash(ROOT) == ledger["source_sha256"], "Build inputs changed during verification")
        ledger["images"] = {v: {"production": sizes[v]["img_sha256"], "benchmark": measured_sizes[v]["img_sha256"]}
                            for v in VARIANTS}
        ledger["software_gate"] = "PASS"
        ledger["status"] = "PARTIAL"
        # The report remains useful even if this runs without an interactive agent.
        a,b = (sizes[v] for v in VARIANTS)
        report = ["# M7 自动核验结果", "",
                  "固定基准的 PCA10056 bleprph。两次独立构建的原始载荷和 MCUboot 镜像逐字节一致。", "",
                  "| 字节 | C | Rust | Rust − C |", "|---|---:|---:|---:|"]
        for label,key in (("应用载荷","raw_flash_bytes"),("带头和 TLV 的镜像","packaged_flash_bytes"),
                          (".data + .bss","static_data_bss_bytes")):
            report.append(f"| {label} | {a[key]} | {b[key]} | {b[key]-a[key]:+d} |")
        report.extend(["",f"两侧通过同一组 {len(cases['c'])} 个 native NimBLE Host 测试。",
                       "原版安全特征和 SMP echo 通知通过独立 native ATT 测试。RTC0 的两种换算通过 4,114 个共同输入的 ARM 检查。",
                       f"Renode 双节点记录广播、连接、断开及重连。GATT 服务发现状态为 C {air['c']['service_discovery']}、Rust {air['rust']['service_discovery']}。",
                       "附加测量镜像在模型上各完成 1,056 次任务交接和 RTC0 中断唤醒。",
                       "本流程没有采集实板射频、时延、栈高水位或内存池使用量。硬件门槛待验证。"])
        (REPORT/"SUMMARY.md").write_text("\n".join(report)+"\n")
    except Exception:
        ledger["status"]="FAIL"
        traceback.print_exc()
    finally:
        ledger["finished"]=now()
        write()
    return 0 if ledger.get("software_gate") == "PASS" and ledger["status"] == "PARTIAL" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--release", action="store_true", help="check finished verification and physical captures; only PASS exits 0")
    parser.add_argument("--board-evidence", type=Path, help="directory with peer, peripheral UART and timing captures")
    mode.add_argument("--background",action="store_true",help="run in a detached POSIX session")
    args = parser.parse_args()
    if args.board_evidence and not args.release:
        parser.error("--board-evidence requires --release")
    if args.release:
        sys.exit(release(ROOT, REPORT, args.board_evidence))
    sys.exit(main(args.background))
