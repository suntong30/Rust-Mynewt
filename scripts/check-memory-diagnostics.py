#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the configured pool diagnostic assertions in separate native processes."""
import json
import signal
import subprocess
import tempfile
from common import LOGS, REPORTS, STAGE, env, project

checks = {"poison": "*p == os_mem_poison", "guard": "*tgt == OS_MEMPOOL_GUARD_PATTERN",
          "duplicate": "block != (struct os_memblock *)block_addr"}
results = {}
for variant in ("c", "rust"):
    elf = project(variant)/"bin/targets/memory-native/app/apps/memory/memory.elf"
    for fault, condition in checks.items():
        command = f"RUST_MYNEWT_MEMORY_FAULT={fault} " + str(elf)
        with tempfile.TemporaryDirectory() as scratch:
            test = subprocess.run([elf], cwd=scratch, env=dict(env(), RUST_MYNEWT_MEMORY_FAULT=fault),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10, text=True)
        log = LOGS/f"{variant}-memory-{fault}.log"
        log.write_text(f"$ {command}\n{test.stdout}\nexit={test.returncode}\n")
        diagnostic = condition if variant == "c" or STAGE not in ("mempool", "mbuf", "msys", "core") else "Mynewt kernel invariant"
        if test.returncode != -signal.SIGABRT or diagnostic not in test.stdout:
            raise RuntimeError(f"{variant} failed to detect {fault}: {log}")
        results[variant+"/"+fault] = dict(command=command, exit=test.returncode, diagnostic=diagnostic, log=str(log))
(REPORTS/"memory-diagnostics.json").write_text(json.dumps(results,indent=2)+"\n")
print("PASS six native assertion failures: poison, guard, duplicate return in both kernels")
