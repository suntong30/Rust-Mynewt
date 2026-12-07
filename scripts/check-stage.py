#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the original kernel, a single cumulative migration, and compare their evidence."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from common import M5, M6, ROOT, STAGES, renode_words

parser = argparse.ArgumentParser()
parser.add_argument("stage", choices=STAGES)
args = parser.parse_args()
stage = args.stage
out = M6 if stage == "core" else (M5 if stage == "msys" else M5/"stages"/stage)
logs = out/"logs"
workflow = logs/"stage"
workflow.mkdir(parents=True, exist_ok=True)
expected = json.loads((ROOT/"apps/lifecycle/expected-trace.json").read_text())
ipc_expected = json.loads((ROOT/"apps/ipc/expected-trace.json").read_text())
gold = json.loads((ROOT/"apps/memory/expected-stress.json").read_text())
sched = json.loads((ROOT/"apps/scheduler_test/expected-trace.json").read_text())
result = {"stage": stage, "steps": [], "runs": {}, "status": "RUNNING"}
report = out/"stage.json"

def save():
    report.write_text(json.dumps(result, indent=2)+"\n")

def run(*args):
    path = workflow/("-".join(args)+".log")
    cmd = [str(ROOT/"scripts"/args[0]), *args[1:]]
    recorded = f"MYNEWT_KERNEL_STAGE={stage} scripts/"+shlex.join(args)
    with path.open("w") as f:
        f.write("$ "+recorded+"\n")
        f.flush()
        rc = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, MYNEWT_KERNEL_STAGE=stage),
                            stdout=f, stderr=subprocess.STDOUT).returncode
    result["steps"].append(dict(command=recorded, exit=rc, log=str(path.relative_to(ROOT))))
    save()
    if rc:
        raise RuntimeError(path.read_text()[-2200:])
    return path.read_text()

def exercise(variant):
    run("run.py", variant, "selftest")
    cases = re.findall(r"^\[pass\] (\w+/\w+)", (logs/f"{variant}-selftest-runtime.log").read_text(), re.M)
    if len(set(cases)) != 35 or len(cases) != 35:
        raise ValueError("unexpected kernel selftest count")
    run("run.py", variant, "sched-native")
    native = run("run.py", variant, "sched-run")
    if "sched-trace "+" ".join(map(str, sched)) not in native:
        raise ValueError("unexpected scheduler sequence")
    traces = {}
    for target in ("lifecycle-native","lifecycle","lifecycle-opt"):
        run("run.py", variant, target)
        if target.endswith("-native"):
            log = run("run.py", variant, "lifecycle-run")
            context = {"delivery": "native HAL timer task"}
        else:
            log = run("emulate.py", variant, target)
            words = renode_words((logs/f"{variant}-{target}-renode.log").read_text())
            if words[:3] != [0, 1, 24] or not words[3] or words[4] != len(expected):
                raise ValueError(f"timer IRQ or idle deadline mismatch: {words}")
            context = {"delivery":"nRF52840 TIMER0 in Renode", "ipsr":words[2], "tickless_idle_request":words[3]}
        line, = re.findall(r"^lifecycle-trace ([0-9 ]+)$", log, re.M)
        events = list(map(int, line.split()))
        if events != expected:
            raise ValueError(f"{variant}/{target}: {events}")
        traces[target] = dict(events=events, **context)
    ipc = {}
    for target in ("ipc-native", "ipc", "ipc-opt"):
        run("run.py", variant, target)
        if target == "ipc-native":
            log = run("run.py", variant, "ipc-run")
            irq = None  # Native HAL posts on its timer task.
        else:
            log = run("emulate.py", variant, target)
            words = renode_words((logs/f"{variant}-{target}-renode.log").read_text())
            if words[:4] != [0, 1, 24, len(ipc_expected)]:
                raise ValueError(f"{variant}/{target}: unexpected IPC completion/IRQ {words[:4]}")
            irq = words[2]
        line, = re.findall(r"^ipc-trace ([0-9 ]+)$", log, re.M)
        events = list(map(int, line.split()))
        if events != ipc_expected:
            raise ValueError(f"{variant}/{target}: unexpected IPC order {events}")
        line, = re.findall(r"^ipc-waits (\d+ \d+ \d+)$", log, re.M)
        elapsed = list(map(int, line.split()))
        if any(t < minimum for t, minimum in zip(elapsed, (3, 5, 3))):
            raise ValueError(f"{variant}/{target}: premature IPC timeout {elapsed}")
        ipc[target] = dict(events=events, ipsr=irq, elapsed_ticks=elapsed)
    memory = {}
    for target in ("memory-native", "memory", "memory-opt"):
        run("run.py", variant, target)
        output = run("run.py", variant, "memory-run") if target == "memory-native" else run("emulate.py", variant, target)
        reading, = re.findall(r"^memory-stress ([0-9 ]+)$", output, re.M)
        actual = list(map(int, reading.split()))
        if actual != [gold["pool_operations"], gold["packet_scenarios"], *gold["digests"]]:
            raise ValueError(f"{variant}/{target} memory stress mismatch: {actual}")
        memory[target] = dict(pool_operations=actual[0], packet_scenarios=actual[1], digests=actual[2:], seeds=gold["seeds"])
    return {"upstream":cases, "memory":memory, "scheduler_events":sched, "lifecycle":traces, "ipc":ipc}

try:
    for variant in ("c", "rust"):
        result["runs"][variant] = exercise(variant)
        save()
    baseline = result["runs"]["c"]
    candidate = result["runs"]["rust"]
    if baseline["upstream"] != candidate["upstream"]:
        raise ValueError("upstream case order changed")
    for target in ("lifecycle", "lifecycle-opt"):
        c_ticks = baseline["lifecycle"][target]["tickless_idle_request"]
        rust_ticks = candidate["lifecycle"][target]["tickless_idle_request"]
        if rust_ticks != c_ticks:
            raise ValueError(f"{target}: tickless idle request differs: C={c_ticks}, Rust={rust_ticks}")
    for target, observed in candidate["ipc"].items():
        for key in ("events", "ipsr"):
            if observed[key] != baseline["ipc"][target][key]:
                raise ValueError(f"{target}: IPC {key} differs")
    if baseline["memory"] != candidate["memory"]:
        raise ValueError("memory stress differs from the current C reference")
    run("check-memory-diagnostics.py")
    run("audit.py", "selftest", "sched-native", "lifecycle-native", "lifecycle", "lifecycle-opt",
        "ipc-native", "ipc", "ipc-opt", "memory-native", "memory", "memory-opt")
    result["status"] = "PASS"
except Exception as exc:
    result.update(status="FAIL", error=str(exc))
    sys.exit(str(exc))
finally:
    save()
print(f"PASS {stage}: 35 upstream cases, 17 scheduler events, 29 lifecycle events, {len(ipc_expected)} IPC events and memory stress on native and two ARM profiles, six diagnostic controls, ABI/map audit")
