#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build, execute and audit the optional interpreter on both Mynewt kernels."""
import argparse
import fcntl
import gzip
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

from audit import input_sections, symbols
from common import ROOT, LOCK, env, project

OUT = ROOT / "artifacts/wamr"
LOGS = OUT / "logs"


def run(cmd, cwd, log, timeout=300):
    with log.open("w") as stream:
        stream.write(f"$ cd {shlex.quote(str(cwd))} && {shlex.join(map(str, cmd))}\n")
        stream.flush()
        try:
            proc = subprocess.run(cmd, cwd=cwd, env=env(), stdout=stream,
                                  stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired:
            stream.write(f"\ntimeout={timeout}s\n")
            raise
        stream.write(f"\nexit={proc.returncode}\n")
    if proc.returncode:
        raise RuntimeError(f"{proc.returncode} from {cmd[0]}: {log}")
    return log.read_text(errors="replace")


def audit(elf, variant, arm):
    prefix = "arm-none-eabi-" if arm else ""
    table = symbols(prefix+"nm", elf)
    mapping = Path(str(elf)+".map").read_text()
    sections = list(input_sections(mapping))
    link = Path(str(elf)+".cmd").read_text()
    if "--allow-multiple-definition" in link or "muldefs" in link:
        raise ValueError("duplicate providers permitted by link")
    wanted = {"wasm_runtime_load": "libwamr_mynewt.a", "wasm_runtime_call_wasm_a": "libwamr_mynewt.a",
              "os_thread_get_stack_boundary": "libwamr_mynewt.a", "wamr_mynewt_mutex_init": "libwamr_mynewt.a",
              "wamr_mynewt_open": "libs_wamr.a", "invokeNative": "libwamr_mynewt.a",
              "wasm_runtime_create_exec_env": "libwamr_mynewt.a", "os_mutex_init": None, "os_task_init": None,
              "os_eventq_put": None, "os_sem_pend": None, "os_sched": None}
    # Depending on the profile GC can discard the system allocator path.
    for name in ("os_malloc", "os_free", "os_realloc"):
        if name in table:
            wanted[name] = None
    owners = {}
    for name, provider in wanted.items():
        address = table[name][1]
        origins = {origin for lo, hi, origin, _ in sections if lo <= address < hi}
        archive = provider or ("librust_mynewt_kernel.a" if variant == "rust" else "@apache-mynewt-core_kernel_os.a")
        if len(origins) != 1 or f"/{archive}(" not in next(iter(origins)):
            raise ValueError(f"{name}: expected {archive}, found {origins}")
        owners[name] = next(iter(origins)).rsplit("/", 1)[-1]
    if arm:
        attrs = subprocess.check_output([prefix+"readelf","-h","-A",elf], text=True)
        if "soft-float ABI" not in attrs or "v7E-M" not in attrs:
            raise ValueError("ARM ABI mismatch")
    stub = "invokeNative_thumb.s.obj" if arm else "invokeNative_em64.s.obj"
    if not owners["invokeNative"].endswith(f"({stub})"):
        raise ValueError(f"Unexpected native call assembly: {owners['invokeNative']}")
    return owners


def verify(variant, target, clean):
    work = project(variant)
    base = work/"bin/targets"/target
    arm = target != "wamr-native"
    label = f"{variant}-{target}"
    with (work/f".{target}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if clean:
            run(["newt", "clean", target], work, LOGS/f"{label}-clean.log")
        run(["newt", "-j", "6", "build", target], work, LOGS/f"{label}-build.log")
        elf, = base.glob("app/apps/wamr_test/*.elf")
        owners = audit(elf, variant, arm)
        digest = hashlib.sha256(elf.read_bytes()).hexdigest()
        mapping = Path(str(elf)+".map").read_bytes()
        map_archive = OUT/"maps"/f"{label}.map.gz"
        map_archive.parent.mkdir(exist_ok=True)
        map_archive.write_bytes(gzip.compress(mapping, mtime=0))
        syscfg = (base/"generated/include/syscfg/syscfg.h").read_bytes()
        cfg_digest = hashlib.sha256(syscfg).hexdigest()
        layouts = None
        if variant == "rust":
            abi = json.loads((base/"rust-abi/abi.json").read_text())
            expected = "thumbv7em-none-eabi" if arm else "x86_64-unknown-linux-gnu"
            if abi["target"] != expected or abi["syscfg_sha256"] != cfg_digest or not abi["values"]:
                raise ValueError("Rust layout probe does not match the firmware")
            layouts = dict(rust_target=expected, checked_values=len(abi["values"]))
        config = {name.decode(): int(value) for name, value in re.findall(
            rb"^#define MYNEWT_VAL_WAMR_(\w+) (\d+)$", syscfg, re.M)}
        workers = config["WORKERS"]
        memory = {}
        if arm:
            sections = subprocess.check_output(["arm-none-eabi-size", "-A", elf], text=True)
            memory = {name: int(size) for name, size in re.findall(r"^\.(data|bss)\s+(\d+)", sections, re.M)}
            memory["flash_bin_bytes"] = Path(str(elf)+".bin").stat().st_size
        if not arm:
            with tempfile.TemporaryDirectory() as scratch:
                log = run([elf], scratch, LOGS/f"{label}-run.log", 30)
        # emulate.py takes the same target lock itself.
    if arm:
        log = run([sys.executable, ROOT/"scripts/emulate.py", variant, target,
                   "--expect-elf-sha256", digest, "--log-dir", LOGS],
                  ROOT, LOGS/f"{label}-run.log", 90)
    actual, = re.findall(r"^wamr-result ([\d ]+)$", log, re.M)
    expected = [0, 1, 1 | (1 << (workers-1)), 100, 1000, 3, 4]
    observed = list(map(int, actual.split()))
    if (len(observed) != 9 or observed[:7] != expected or not 0 < observed[7] <= config["POOL_BYTES"]
            or observed[8] != int(workers > 1)):
        raise ValueError(f"{label}: {actual}")
    return dict(status="PASS", execution="Renode nRF52840" if arm else "Newt native",
                config=config, events=observed[:7], pool_peak_bytes=observed[7],
                overlapping_guest_calls="PASS" if observed[8] else "single worker",
                image=memory, owners=owners, elf_sha256=digest, syscfg_sha256=cfg_digest,
                rust_abi=layouts, map=str(map_archive.relative_to(OUT)), map_sha256=hashlib.sha256(mapping).hexdigest())


def regression(variant):
    run([sys.executable, ROOT/"scripts/run.py", variant, "selftest", "--log-dir", LOGS],
        ROOT, LOGS/f"{variant}-kernel-regression.log", 510)
    trace = (LOGS/f"{variant}-selftest-runtime.log").read_text()
    cases = sorted(re.findall(r"^\[pass\] (\w+/\w+)", trace, re.M))
    suites = {name.split("/")[0] for name in cases}
    if "[fail]" in trace or len(cases) != 35 or len(set(cases)) != 35 or len(suites) != 8:
        raise ValueError(f"{variant}: unexpected upstream test results in {LOGS}")
    return dict(status="PASS", suites=len(suites), cases=cases)


def record(table, label, check, *args):
    try:
        result = check(*args)
    except (RuntimeError, ValueError, OSError, LookupError, subprocess.SubprocessError, SystemExit) as error:
        result = dict(status="FAIL", detail=str(error))
    table[label] = result
    print(label, result["status"], result.get("detail", ""), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("c", "rust"))
    parser.add_argument("--target", choices=("wamr-native", "wamr", "wamr-opt"))
    parser.add_argument("--clean", action="store_true", help="rebuild selected WAMR targets from clean Newt outputs")
    args = parser.parse_args()
    checks = ROOT/".work/wamr-checks"
    checks.mkdir(parents=True, exist_ok=True)
    selection = f"{args.variant or 'both'}-{args.target or 'all'}"
    if args.variant or args.target:
        OUT = checks/selection
        LOGS = OUT/"logs"
    suite_lock = (checks/f"{selection}.lock").open("a")
    fcntl.flock(suite_lock, fcntl.LOCK_EX)
    LOGS.mkdir(parents=True, exist_ok=True)
    ledger = dict(wamr=LOCK["wamr"][1], mynewt=LOCK["repositories"]["apache-mynewt-core"][1],
                  hardware="NOT RUN", results={})
    for target in ([args.target] if args.target else ("wamr-native","wamr","wamr-opt")):
        for variant in ([args.variant] if args.variant else ("c","rust")):
            record(ledger["results"], f"{variant}/{target}", verify, variant, target, args.clean)
    if not args.variant and not args.target:
        for variant in ("c", "rust"):
            record(ledger["results"], f"{variant}/kernel-selftest", regression, variant)
        mismatches = []
        for target in ("wamr-native","wamr","wamr-opt"):
            c, rust = [ledger["results"][f"{v}/{target}"] for v in ("c","rust")]
            if c["status"] == rust["status"] == "PASS" and c["syscfg_sha256"] != rust["syscfg_sha256"]:
                mismatches.append(f"{target}: different effective syscfg")
        c, rust = [ledger["results"][f"{v}/kernel-selftest"] for v in ("c","rust")]
        if c["status"] == rust["status"] == "PASS" and c["cases"] != rust["cases"]:
            mismatches.append("different upstream test cases")
        ledger["comparison_errors"] = mismatches
        for mismatch in mismatches:
            print(mismatch, file=sys.stderr)
        ledger["software_status"] = "FAIL" if mismatches or any(
            r["status"] != "PASS" for r in ledger["results"].values()) else "PASS"
        with tempfile.NamedTemporaryFile(dir=OUT, mode="w", delete=False) as f:
            json.dump(ledger, f, indent=2)
            f.write("\n")
        Path(f.name).chmod(0o644)
        Path(f.name).replace(OUT/"verification.json")
        sys.exit(ledger["software_status"] != "PASS")
    print(LOGS)
    sys.exit(any(r["status"] != "PASS" for r in ledger["results"].values()))
