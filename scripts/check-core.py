#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify the assertion boundary and the M6 C-vs-Rust runtime observations."""
import json
import signal
import subprocess
import tempfile
from common import env, project, LOGS, REPORTS, renode_words

runs = {}
for variant in ("c", "rust"):
    elf = project(variant)/"bin/targets/core-check-native/app/apps/core_test/core_test.elf"
    with tempfile.TemporaryDirectory() as scratch:
        test = subprocess.run([elf], cwd=scratch, env=dict(env(), RUST_MYNEWT_SANITY_EXPIRE="1"),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10, text=True)
    log = LOGS/f"{variant}-sanity-expired.log"
    log.write_text(f"$ RUST_MYNEWT_SANITY_EXPIRE=1 {elf}\n{test.stdout}\nexit={test.returncode}\n")
    diag = "os_sanity_run" if variant == "c" else "Mynewt kernel invariant"
    if test.returncode != -signal.SIGABRT or diag not in test.stdout or "testing expired sanity check" not in test.stdout:
        raise ValueError(f"{variant}: expected expiry assertion; see {log}")
    if "core-check PASS" not in (LOGS/f"{variant}-core-run.log").read_text():
        raise ValueError(f"{variant}: native core fixture did not complete")
    captures = {}
    for target, boundary in (("core-check", [0x126,0]), ("core-check-opt", [0x100,0]),
                             ("core-check-assert", [0x100,1])):
        values = renode_words((LOGS/f"{variant}-{target}-renode.log").read_text())
        if values != [0,1,24,1,3124,1234,*boundary]:
            raise ValueError(f"{variant}/{target}: {values}")
        captures[target] = dict(timer_ipsr=values[2], saved_r4_r11=values[3], device_order=values[4],
                                nested_irq_order=values[5], reset_ipsr=values[6]-0x100, reset_primask=values[7])
    runs[variant] = dict(native="PASS", expired_sanity=dict(exit=test.returncode, diagnostic=diag), renode=captures)
if runs["rust"]["renode"] != runs["c"]["renode"]:
    raise ValueError("M6 exception/initialization observations differ")
(REPORTS/"core-runtime.json").write_text(json.dumps(runs,indent=2)+"\n")
print("PASS native and Renode comparisons, signed sanity deadline, eight saved registers, TIMER0 and EGU2 exception paths")
