#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute M6 gates, keeping a machine-readable record of actual outcomes."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
# The full milestone always audits the final candidate; check-stage selects
# earlier providers explicitly in each child process.
os.environ["MYNEWT_KERNEL_STAGE"] = "core"
from common import LOGS, REPORTS, ROOT

steps = [["doctor.py"], ["run.py", "rust", "host-test"]]
steps += [["check-stage.py", "core"], ["check-rust-native.py"]]
for variant in ("c", "rust"):
    steps += [["run.py", variant, name] for name in ("blinky", "smoke", "smoke-opt", "selftest", "smoke-native",
              "native-run", "sched", "sched-opt", "sched-trace", "sched-native", "sched-run", "core-check-native", "core-run", "core-check", "core-check-opt")]
steps += [["audit.py"], ["residual.py"], ["inventory.py"], ["unsafe-inventory.py"]]
steps += [["emulate.py", variant, target] for variant in ("c", "rust") for target in
          ("blinky", "smoke", "smoke-opt", "sched", "sched-opt", "sched-trace", "core-check", "core-check-opt")]
steps += [["emulate.py", variant, "core-check", "--fault", "assert"] for variant in ("c", "rust")]
steps += [["check-scheduling.py"], ["check-core.py"], ["check-rebuild.py"]]
outdir = LOGS/"workflow"
outdir.mkdir(parents=True, exist_ok=True)
ledger = REPORTS/"verification.json"
results = [{"command": "scripts/"+shlex.join(args), "status": "NOT RUN"} for args in steps]
report = dict(started=datetime.now(timezone.utc).isoformat(), steps=results,
              physical_board={"status": "NOT RUN", "scope": "PCA10056 boot, physical IRQs, GPIO and clock behaviour"})

def save():
    ledger.write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n")

save()
for args, result in zip(steps, results):
    cmd = [ROOT/"scripts"/args[0], *args[1:]]
    log = outdir/("-".join(args)+".log")
    with log.open("w") as f:
        f.write("$ "+result["command"]+"\n")
        f.flush()
        outcome = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    result.update(exit=outcome.returncode, status="FAIL" if outcome.returncode else "PASS",
                  log=str(log.relative_to(ROOT)))
    lines = log.read_text(errors="replace").splitlines()
    if not outcome.returncode and args[0] == "emulate.py":
        result["readings"] = lines[-1].split(": ", 1)[-1].split(" (")[0]
    if not outcome.returncode and args[-1] == "native-run":
        result["runtime"] = next(s for s in lines if s.startswith("kernel_smoke PASS"))
    if not outcome.returncode and args[-1] == "selftest":
        trace = (LOGS/f"{args[1]}-selftest-runtime.log").read_text()
        cases = re.findall(r"^\[pass\] (\w+/\w+)", trace, re.M)
        result["cases"] = cases
        result["suites"] = sorted({case.split("/")[0] for case in cases})
        if len(set(cases)) != 35 or len(result["suites"]) != 8 or "[fail]" in trace.lower():
            result.update(status="FAIL", reason="Unexpected baseline selftest case or suite set")
    if not outcome.returncode and args[-1] == "host-test":
        result["runtime"] = next(s for s in lines if s.startswith("test result:"))
    save()
    print(result["status"], result["command"], flush=True)
    if result["status"] != "PASS":
        sys.exit("\n".join(lines[-12:])+f"\nSee {log}")
report["finished"] = datetime.now(timezone.utc).isoformat()
save()
