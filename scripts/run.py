#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import argparse
import fcntl
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from common import ROOT, LOGS, env, project

parser = argparse.ArgumentParser(description="Build one Newt target or run a test, saving the command and its exit status.")
parser.add_argument("variant", choices=("c", "rust"))
parser.add_argument("action", choices=("blinky", "smoke", "smoke-opt", "smoke-native", "selftest", "native-run", "host-test",
                                      "sched", "sched-opt", "sched-trace", "sched-native", "sched-run", "lifecycle", "lifecycle-opt", "lifecycle-native", "lifecycle-run", "ipc", "ipc-opt", "ipc-native", "ipc-run", "memory", "memory-opt", "memory-native", "memory-run", "core-check", "core-check-opt", "core-check-native", "core-run"))
parser.add_argument("--log-dir", type=Path, default=LOGS)
args = parser.parse_args()
work = project(args.variant)
logs = args.log_dir.resolve()
logs.mkdir(parents=True, exist_ok=True)
if args.action == "selftest":
    cmd = ["newt", "-j", "6", "test", "@apache-mynewt-core/kernel/os"]
elif args.action == "host-test":
    cmd = ["cargo", "test", "--locked", "--offline", "--manifest-path", str(ROOT / "rust/Cargo.toml"), "--lib"]
elif args.action == "native-run":
    cmd = [str(work / "bin/targets/smoke-native/app/apps/kernel_smoke/kernel_smoke.elf")]
elif args.action == "lifecycle-run":
    cmd = [str(work / "bin/targets/lifecycle-native/app/apps/lifecycle/lifecycle.elf")]
elif args.action == "core-run":
    cmd = [str(work / "bin/targets/core-check-native/app/apps/core_test/core_test.elf")]
elif args.action == "memory-run":
    cmd = [str(work / "bin/targets/memory-native/app/apps/memory/memory.elf")]
elif args.action == "ipc-run":
    cmd = [str(work / "bin/targets/ipc-native/app/apps/ipc/ipc.elf")]
elif args.action == "sched-run":
    cmd = [str(work / "bin/targets/sched-native/app/apps/scheduler_test/scheduler_test.elf")]
else:
    cmd = ["newt", "-j", "6", "build", args.action]

def execute(log, cwd, cmd):
    line = f"$ cd {shlex.quote(str(cwd))} && {shlex.join(cmd)}\n"
    log.write(line)
    log.flush()
    try:
        result = subprocess.run(cmd, cwd=cwd, env=env(), stdout=log, stderr=subprocess.STDOUT, timeout=240)
        return result.returncode
    except subprocess.TimeoutExpired:
        log.write("Timed out after 240 s\n")
        return 124

path = logs / f"{args.variant}-{args.action}.log"
lock_target = {"native-run": "smoke-native", "sched-run": "sched-native", "lifecycle-run": "lifecycle-native", "ipc-run": "ipc-native", "core-run": "core-check-native", "memory-run": "memory-native"}.get(args.action, args.action)
with (work/f".{lock_target}.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if args.action == "selftest" and args.variant == "rust":
        # Newt's unit-test builder does not track Cargo inputs. Require the
        # final link hook to update the crate even on a cache hit.
        for recipe in (work/"bin/targets/unittest/kernel_os_selftest/app").glob("**/*.elf.cmd"):
            recipe.unlink()
    with path.open("w") as log, tempfile.TemporaryDirectory() as scratch:
        status = execute(log, scratch if args.action in ("native-run", "sched-run", "lifecycle-run", "ipc-run", "memory-run", "core-run") else work, cmd)
        if status == 0 and args.action == "selftest":
            elf, = (work/"bin/targets/unittest").rglob("@apache-mynewt-core_kernel_os_selftest.elf")
            # Newt discards successful stdout; run the same ELF to retain each case result.
            with (logs/f"{args.variant}-selftest-runtime.log").open("w") as trace:
                status = execute(trace, scratch, [str(elf)])
                trace.write(f"\nexit={status}\n")
        log.write(f"\nexit={status}\n")
lines = path.read_text(errors="replace").splitlines()
if status == 0 and args.action == "native-run":
    if not any(line.startswith(f"kernel_smoke PASS rust={int(args.variant == 'rust')} ") for line in lines):
        sys.exit(f"Missing runtime result in {path}")
print("\n".join(lines[-(25 if status else 8):]))
print(path)
sys.exit(status)
