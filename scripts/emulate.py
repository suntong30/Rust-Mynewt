#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the actual application ELF from its image vectors on Renode's DK model."""
import argparse
import fcntl
import hashlib
from nrf_model import board_model
from pathlib import Path
import re
import shlex
import subprocess
from common import LOGS, ROOT, TOOLS, project, renode_words

parser = argparse.ArgumentParser()
parser.add_argument("variant", choices=["c", "rust"])
parser.add_argument("target", choices=["blinky", "smoke", "smoke-opt", "sched", "sched-opt", "sched-trace", "lifecycle", "lifecycle-opt", "ipc", "ipc-opt", "memory", "memory-opt", "core-check", "core-check-opt", "wamr", "wamr-opt"])
parser.add_argument("--fault", choices=["irq", "assert", "reset"], help="terminal path for core-check firmware")
parser.add_argument("--expect-elf-sha256", help="require the same ELF that passed the symbol audit")
parser.add_argument("--log-dir", type=Path, help="directory for this emulator transcript")
args = parser.parse_args()
if args.fault and not args.target.startswith("core-check"):
    parser.error("--fault requires a core-check target")
work = project(args.variant)
# Share the builder's target lock for the lifetime of this Renode invocation.
# Stage comparisons can use the same pristine ELF, model and monitor script.
target_lock = (work / f".{args.target}.lock").open("a")
fcntl.flock(target_lock, fcntl.LOCK_EX)
target = work / "bin/targets" / args.target
elf, = target.glob("app/apps/*/*.elf")
if args.expect_elf_sha256 and hashlib.sha256(elf.read_bytes()).hexdigest() != args.expect_elf_sha256:
    raise SystemExit("ELF changed between audit and emulation")
run_dir = target / "renode"
run_dir.mkdir(exist_ok=True)
model = TOOLS / "renode"
board_model(run_dir)
symbols = {}
for line in subprocess.check_output(["arm-none-eabi-nm", "-n", "-C", elf], text=True).splitlines():
    parts = line.split()
    if len(parts) == 3:
        symbols[parts[2]] = int(parts[0], 16)
vector = symbols["g_pfnVectors"]
commands = ["mach create", f"machine LoadPlatformDescription @{run_dir/'board.repl'}",
            # Provision the model's reset pins and NFCPINS as on a configured DK.
            "sysbus WriteDoubleWord 0x10001200 18", "sysbus WriteDoubleWord 0x10001204 18",
            "sysbus WriteDoubleWord 0x1000120c 0xfffffffe", f"sysbus LoadELF @{elf}",
            f"sysbus.cpu SP `sysbus ReadDoubleWord {vector:#x}`",
            f"sysbus.cpu PC `sysbus ReadDoubleWord {vector+4:#x}`", 'emulation RunFor "0.25"']
blinky = args.target == "blinky"
scheduler = args.target.startswith("sched")
if blinky:
    idle_stack = "g_idle_task_stack" if "g_idle_task_stack" in symbols else "rust_mynewt_kernel::init::IDLE_STACK"
    sample = [f'sysbus ReadDoubleWord {symbols["g_task1_loops"]:#x}', "sysbus ReadDoubleWord 0x50000504"]
    sample += [f'sysbus ReadDoubleWord {symbols[idle_stack] + 4*i:#x}' for i in range(4)]
    commands.extend([*sample, 'emulation RunFor "1.0"', *sample, 'emulation RunFor "1.0"', *sample])
elif args.target.startswith("wamr"):
    commands.append('emulation RunFor "2"')
    for i in range(9):
        commands.append(f'sysbus ReadDoubleWord {symbols["wamr_evidence"]+4*i:#x}')
elif args.target.startswith("core-check"):
    commands.append('emulation RunFor "0.25"')
    for name in ("core_line", "core_pass", "core_irq", "core_registers", "core_devices", "core_nested"):
        commands.append(f'sysbus ReadDoubleWord {symbols[name]:#x}')
    # Use the same fault request and real vector table in both images. The shared
    # test intercepts only the final board reset so the monitor can read IPSR.
    mode = {"reset":1, "assert":2, "irq":3}[args.fault or ("reset" if args.target.endswith("-opt") else "irq")]
    commands.extend([f'sysbus WriteDoubleWord {symbols["core_mode"]:#x} {mode}', 'emulation RunFor "0.15"',
                     f'sysbus ReadDoubleWord {symbols["core_reset"]:#x}', f'sysbus ReadDoubleWord {symbols["core_mask"]:#x}'])
elif args.target.startswith("lifecycle"):
    commands.append('emulation RunFor "0.2"')
    for name in ("lifecycle_failed", "lifecycle_pass", "timer_context", "idle_requested", "lifecycle_count"):
        commands.append(f'sysbus ReadDoubleWord {symbols[name]:#x}')
    for i in range(32):
        commands.append(f'sysbus ReadDoubleWord {symbols["lifecycle_trace"]+4*i:#x}')
elif args.target.startswith("memory"):
    commands.append('emulation RunFor "2.0"')
    for name in ("memory_failed", "memory_pass", "memory_pool_ops", "memory_chain_ops"):
        commands.append(f'sysbus ReadDoubleWord {symbols[name]:#x}')
    for i in range(4):
        commands.append(f'sysbus ReadDoubleWord {symbols["memory_digest"]+4*i:#x}')
elif args.target.startswith("ipc"):
    commands.append('emulation RunFor "0.5"')
    for name in ("ipc_failed", "ipc_pass", "ipc_irq", "ipc_count"):
        commands.append(f'sysbus ReadDoubleWord {symbols[name]:#x}')
    for i in range(40):
        commands.append(f'sysbus ReadDoubleWord {symbols["ipc_trace"]+4*i:#x}')
    for i in range(3):
        commands.append(f'sysbus ReadDoubleWord {symbols["ipc_wait_ticks"]+4*i:#x}')
elif scheduler:
    for name in ("sched_failed_line", "sched_test_pass", "sched_trace_len"):
        commands.append(f'sysbus ReadDoubleWord {symbols[name]:#x}')
    for i in range(24):
        commands.append(f'sysbus ReadDoubleWord {symbols["sched_trace"] + 4*i:#x}')
else:
    commands.append(f'sysbus ReadDoubleWord {symbols["kernel_smoke_passed"]:#x}')
    if args.variant == "rust":
        commands.append(f'sysbus ReadDoubleWord {symbols["kernel_smoke_marker"]:#x}')
script = run_dir/"run.resc"
script.write_text("\n".join([*commands, "quit", ""]))
cmd = list(map(str, [model/"renode", "--disable-xwt", "--console", "--plain", "--config",
                      run_dir/"renode.config", script]))
raw = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     timeout=45, text=True)
suffix = "-"+args.fault if args.fault else ""
log = LOGS/f"{args.variant}-{args.target}{suffix}-renode.log"
if args.target.startswith("wamr"):
    log = ROOT/"artifacts/wamr/logs"/log.name
if args.log_dir:
    log = args.log_dir.resolve()/log.name
if args.log_dir or args.target.startswith("wamr"):
    log.parent.mkdir(parents=True, exist_ok=True)
log.write_text("$ "+shlex.join(cmd)+"\n"+raw.stdout+f"\nexit={raw.returncode}\n")
values = renode_words(raw.stdout)
if blinky:
    passed = (len(values) == 18 and values[0] >= 1 and
              all(values[i] == values[i-6]+1 and (values[i+1]^values[i-5]) & (1<<13) for i in (6, 12)) and
              all(values[i+2:i+6] == [0xdeadbeef]*4 for i in (0, 6, 12)))
elif args.target.startswith("wamr"):
    cfg = (target/"generated/include/syscfg/syscfg.h").read_text()
    workers = int(re.search(r"^#define MYNEWT_VAL_WAMR_WORKERS (\d+)$", cfg, re.M)[1])
    pool = int(re.search(r"^#define MYNEWT_VAL_WAMR_POOL_BYTES (\d+)$", cfg, re.M)[1])
    passed = (len(values) == 9 and values[:7] == [0, 1, 1 | (1 << (workers-1)), 100, 1000, 3, 4]
              and 0 < values[7] <= pool and values[8] == int(workers > 1))
    if passed:
        print("wamr-result", *values)
elif args.target.startswith("core-check"):
    passed = values == [0, 1, 24, 1, 3124, 1234, 0x126 if mode == 3 else 0x100, 1 if mode == 2 else 0]
    if passed:
        print("core-check", *values)
elif args.target.startswith("lifecycle"):
    passed = len(values) == 37 and values[:2] == [0, 1] and values[2] != 0 and values[3] > 0 and 0 < values[4] <= 32
    if passed:
        print("lifecycle-trace", *values[5:5+values[4]])
elif args.target.startswith("memory"):
    passed = len(values) == 8 and values[:4] == [0, 1, 8192, 512]
    if passed:
        print("memory-stress", *values[2:])
elif args.target.startswith("ipc"):
    passed = (len(values) == 47 and values[:3] == [0, 1, 24] and 0 < values[3] <= 40
              and all(elapsed >= delay for elapsed, delay in zip(values[-3:], (3, 5, 3))))
    if passed:
        print("ipc-waits", *values[-3:])
        print("ipc-trace", *values[4:4+values[3]])
elif scheduler:
    passed = len(values) == 27 and values[:2] == [0, 1] and 0 < values[2] <= 24
    if passed:
        print("sched-trace", *values[3:3 + values[2]])
else:
    cfg = (target/"generated/include/syscfg/syscfg.h").read_text()
    ticks = int(re.search(r"^#define MYNEWT_VAL_OS_TICKS_PER_SEC (\d+)$", cfg, re.M)[1])
    passed = values == ([1, 0x81018200 ^ ticks] if args.variant == "rust" else [1])
if raw.returncode or not passed:
    raise SystemExit(f"FAIL {args.variant}/{args.target} readings={values} ({log})")
print(f"PASS Renode {args.variant}/{args.target}: {[hex(v) for v in values]} ({log})")
