#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh ARM builds and dependency invalidation in a disposable project."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from common import LOGS, ROOT, REPORTS

LOGS.mkdir(parents=True, exist_ok=True)
report = {}


def run(tree, variant, action, label, expected="pass"):
    cmd = [tree/"scripts/run.py", variant, action]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = tree/"artifacts/m6/logs"/f"{variant}-{action}.log"
    details = log.read_text() if log.exists() else result.stdout
    (LOGS/f"rebuild-{label}.log").write_text(details)
    if expected == "pass":
        good = result.returncode == 0
    elif expected == "unsupported-cpu-clock":
        good = result.returncode != 0 and "Unsupported CPU timer:" in details
    elif expected == "core-clock":
        good = result.returncode != 0 and "core check failed at" in details and "exit=-6" in details
    elif expected == "layout":
        good = result.returncode != 0 and "error[E0080]" in details and "RUST_MYNEWT_TICKS" in details
    elif expected == "lifecycle":
        good = result.returncode != 0 and "lifecycle failure at" in details and "exit=-4" in details
    elif expected == "memory":
        good = result.returncode != 0 and "memory assertion at" in details and "exit=-4" in details
    elif expected == "ipc":
        good = result.returncode != 0 and "IPC assertion at" in details and "exit=-4" in details
    elif expected == "priority-order":
        good = result.returncode != 0 and "scheduler check failed" in details and "exit=-4" in details
    else:
        good = result.returncode != 0 and "exit=-4" in details and "kernel_smoke PASS" not in details
    if not good:
        raise RuntimeError(label+"\n"+details[-1800:])
    report[label] = dict(command=f"scripts/run.py {variant} {action}", exit=result.returncode, expected=expected)
    return details


def edit(path, before, after):
    data = path.read_text()
    if data.count(before) != 1:
        raise ValueError(f"Unexpected test input: {path}")
    path.write_text(data.replace(before, after))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(tree):
    for f in ("scripts", "targets", "variants", "apps", "rust", "abi"):
        shutil.copytree(ROOT/f, tree/f, symlinks=True, ignore=shutil.ignore_patterns("target", "__pycache__"))
    for f in ("project.yml", "dependencies.json", "rust-toolchain.toml"):
        shutil.copy(ROOT/f, tree/f)
    for f in ("repos", ".tools"):
        (tree/f).symlink_to(ROOT/f)
    arm_apps = {"blinky": "blinky", "smoke": "kernel_smoke", "smoke-opt": "kernel_smoke",
                "sched": "scheduler_test", "sched-opt": "scheduler_test", "sched-trace": "scheduler_test",
                "lifecycle": "lifecycle", "lifecycle-opt": "lifecycle", "ipc": "ipc", "ipc-opt": "ipc", "memory": "memory", "memory-opt": "memory", "core-check":"core_test", "core-check-opt":"core_test"}
    for variant in ("c", "rust"):
        for action, app in arm_apps.items():
            label = f"fresh-{variant}-{action}"
            run(tree, variant, action, label)
            firmware = Path(".work/m6")/variant/"bin/targets"/action/"app/apps"/app/(app+".elf.bin")
            if (ROOT/firmware).read_bytes() != (tree/firmware).read_bytes():
                raise ValueError(f"Fresh build has different loadable bytes: {variant}/{action}")
            report[label]["firmware_sha256"] = digest(tree/firmware)

    run(tree, "rust", "smoke-native", "native-build")
    run(tree, "rust", "native-run", "native-execute")
    cfg = tree/"targets/smoke-native/syscfg.yml"
    cfg.write_text("syscfg.vals:\n    OS_TICKS_PER_SEC: 125\n")
    run(tree, "rust", "smoke-native", "syscfg-build")
    trace = run(tree, "rust", "native-run", "syscfg-execute")
    if "marker=0x8101827d ticks=125" not in trace:
        raise ValueError("C and Rust did not both consume the new tick rate")
    src = tree/"rust/src/lib.rs"
    edit(src, "seed.rotate_left(7)", "seed.rotate_left(6)")
    run(tree, "rust", "smoke-native", "rust-source-build")
    run(tree, "rust", "native-run", "changed-rust-detected", expected="trap")
    edit(src, "seed.rotate_left(6)", "seed.rotate_left(7)")
    header = tree/"abi/probe.h"
    edit(header, "RUST_MYNEWT_TICKS = OS_TICKS_PER_SEC,", "RUST_MYNEWT_TICKS = OS_TICKS_PER_SEC + 1,")
    run(tree, "rust", "smoke-native", "header-mismatch-detected", expected="layout")
    edit(header, "RUST_MYNEWT_TICKS = OS_TICKS_PER_SEC + 1,", "RUST_MYNEWT_TICKS = OS_TICKS_PER_SEC,")
    run(tree, "rust", "smoke-native", "restored-build")
    run(tree, "rust", "native-run", "restored-execute")
    scheduler = tree/"rust/src/sched.rs"
    ordered = "(*next).t_prio <= (*task).t_prio"
    edit(scheduler, ordered, ordered.replace("<=", "<"))
    run(tree, "rust", "sched-native", "changed-tie-build")
    run(tree, "rust", "sched-run", "changed-tie-detected", expected="priority-order")
    edit(scheduler, ordered.replace("<=", "<"), ordered)
    run(tree, "rust", "sched-native", "restored-sched-build")
    run(tree, "rust", "sched-run", "restored-sched-execute")
    for module, label, before, wrong in (
        ("task", "task-count", "g_task_id = id.wrapping_add(1)", "g_task_id = id.wrapping_add(2)"),
        ("time", "clock-carry", "if micros >= 1_000_000", "if micros >= 2_000_000"),
        ("callout", "callout-zero", "ticks.max(1)", "ticks.max(2)"),
    ):
        src = tree/"rust/src"/(module+".rs")
        edit(src, before, wrong)
        run(tree, "rust", "lifecycle-native", label+"-build")
        run(tree, "rust", "lifecycle-run", label+"-detected", expected="lifecycle")
        edit(src, wrong, before)
    run(tree, "rust", "lifecycle-native", "restored-lifecycle-build")
    run(tree, "rust", "lifecycle-run", "restored-lifecycle-execute")

    order = "(*task).t_flags &= !WAIT;\n            for i in 0..count"
    for module, label, before, wrong in (
        ("wait", "ipc-equal-waiters", "(**slot).t_prio <= (*task).t_prio", "(**slot).t_prio < (*task).t_prio"),
        ("mutex", "ipc-priority-restore", "(*current).t_prio = (*mu).mu_prio;",
         "(*current).t_prio = (*mu).mu_prio.wrapping_sub(1);"),
        ("eventq", "ipc-poll-order", order, order.replace("0..count", "(0..count).rev()")),
    ):
        src = tree/"rust/src"/(module+".rs")
        edit(src, before, wrong)
        run(tree, "rust", "ipc-native", label+"-build")
        run(tree, "rust", "ipc-run", label+"-detected", expected="ipc")
        edit(src, wrong, before)
    run(tree, "rust", "ipc-native", "restored-ipc-build")
    run(tree, "rust", "ipc-run", "restored-ipc-execute")

    for module, label, original, wrong in (
        ("mempool", "pool-low-water", "(*mp).mp_min_free.min((*mp).mp_num_free)", "(*mp).mp_min_free.max((*mp).mp_num_free)"),
        ("mbuf", "append-accounting", "grow_packet(m, copied);", "grow_packet(m, copied.wrapping_add(1));"),
        ("msys", "pool-tie", "(**slot).omp_databuf_len <= (*pool).omp_databuf_len", "(**slot).omp_databuf_len < (*pool).omp_databuf_len"),
    ):
        src = tree/"rust/src"/(module+".rs")
        edit(src, original, wrong)
        run(tree, "rust", "memory-native", label+"-build")
        run(tree, "rust", "memory-run", label+"-detected", expected="memory")
        edit(src, wrong, original)
    run(tree, "rust", "memory-native", "restored-memory-build")
    run(tree, "rust", "memory-run", "restored-memory-execute")

    cfg.write_text("syscfg.vals:\n    OS_CPUTIME_FREQ: 32768\n")
    run(tree, "rust", "smoke-native", "unsupported-cpu-clock", expected="unsupported-cpu-clock")
    cfg.write_text("syscfg.vals:\n    OS_TICKS_PER_SEC: 125\n")
    source = tree/"rust/src/cputime.rs"
    edit(source, "ns.wrapping_add(999)", "ns.wrapping_add(0)")
    run(tree, "rust", "core-check-native", "cputime-rounding-build")
    run(tree, "rust", "core-run", "cputime-rounding-detected", expected="core-clock")
    edit(source, "ns.wrapping_add(0)", "ns.wrapping_add(999)")
    run(tree, "rust", "core-check-native", "restored-core-build")
    run(tree, "rust", "core-run", "restored-core-execute")

    # Restore one original provider at a time in an otherwise complete candidate.
    # GNU ld may accept a redundant archive. The provenance audit must identify it.
    overlay = tree/"variants/rust/core.overlay.yml"
    clean = overlay.read_text()
    for module in ("sem", "mempool", "mbuf", "msys", "sanity", "arch_arm", "fault"):
        obj = "os_"+module+".o"
        line = next(line for line in clean.splitlines(keepends=True) if "os_"+module+"\\." in line)
        overlay.write_text(clean.replace(line, ""))
        cmd = ["scripts/run.py", "rust", "memory"]
        result = subprocess.run(cmd, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        details = (tree/"artifacts/m6/logs/rust-memory.log").read_text()
        if result.returncode == 0:
            cmd = ["scripts/audit.py", "memory"]
            result = subprocess.run(cmd, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            details += "\n$ "+" ".join(cmd)+"\n"+result.stdout+f"\nexit={result.returncode}\n"
            detected = (f"extra=['{obj}']" in result.stdout or f"Candidate compiled {obj}" in result.stdout)
        else:
            detected = "multiple definition of" in details and ("os_"+module in details or obj in details)
        label = "forbidden-c-"+module
        logfile = LOGS/("rebuild-"+label+".log")
        logfile.write_text(details)
        if not result.returncode or not detected:
            raise RuntimeError(f"Re-enabled {obj} was not identified: "+details[-1200:])
        report[label] = dict(command=" ".join(cmd), exit=result.returncode, expected="reject "+obj,
                             log=str(logfile.relative_to(ROOT)))
        overlay.write_text(clean)
        # Newt can leave loose .o and .cmd behind after a source selection changes.
        # Start each counterexample with a verified clean archive and object directory.
        shutil.rmtree(tree/".work/m6/rust/bin/targets/memory")


(ROOT/".work").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT/".work", prefix="rebuild-") as scratch:
    check(Path(scratch))
(REPORTS/"rebuild.json").write_text(json.dumps(report, indent=2)+"\n")
print("PASS 28 fresh ARM images, configuration, ABI, scheduler, lifecycle, IPC and memory fault injections; seven forbidden providers")
