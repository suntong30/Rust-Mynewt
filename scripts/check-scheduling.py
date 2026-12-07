#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare actual baseline/candidate task traces and verify the guard failure path."""
import json
import re
import subprocess
import tempfile
from common import LOGS, REPORTS, ROOT, env, project, renode_words

expected = json.loads((ROOT/"apps/scheduler_test/expected-trace.json").read_text())
report = {"events": {}, "stack_guard": {}, "upstream_cases": {}}
for variant in ("c", "rust"):
    work = project(variant)
    runs = {}
    line, = re.findall(r"^sched-trace ([0-9 ]+)$", (LOGS/f"{variant}-sched-run.log").read_text(), re.M)
    runs["native"] = list(map(int, line.split()))
    for target in ("sched", "sched-opt", "sched-trace"):
        text = (LOGS/f"{variant}-{target}-renode.log").read_text()
        values = renode_words(text)
        if values[:3] != [0, 1, len(expected)] or values[3+len(expected):] != [0]*(24-len(expected)):
            raise ValueError(f"{variant}/{target} unexpected completion state {values}")
        runs[target] = values[3:3+len(expected)]
    if any(seq != expected for seq in runs.values()):
        raise ValueError(f"{variant} event order: {runs}")
    report["events"][variant] = runs
    upstream = (LOGS/f"{variant}-selftest-runtime.log").read_text()
    cases = re.findall(r"^\[pass\] (\w+/\w+)", upstream, re.M)
    if len(cases) != 35 or len(set(cases)) != 35 or "[fail]" in upstream.lower() or "exit=0" not in upstream:
        raise ValueError(f"{variant} upstream suite failure")
    report["upstream_cases"][variant] = cases
    elf = work/"bin/targets/sched-native/app/apps/scheduler_test/scheduler_test.elf"
    with tempfile.TemporaryDirectory() as scratch:
        failure = subprocess.run([elf], env=dict(env(), RUST_MYNEWT_TEST_BAD_GUARD="1"),
                                 cwd=scratch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, timeout=10)
    filename = LOGS/f"{variant}-guard-failure.log"
    filename.write_text(f"$ RUST_MYNEWT_TEST_BAD_GUARD=1 {elf}\n"+failure.stdout+f"\nexit={failure.returncode}\n")
    diagnostic = "stack[i] == OS_STACK_PATTERN" if variant == "c" else "scheduler invariant"
    if failure.returncode != -6 or diagnostic not in failure.stdout:
        raise ValueError(f"{variant} corrupt guard did not hit its assertion: {failure.stdout}")
    report["stack_guard"][variant] = dict(exit=failure.returncode, log=str(filename.relative_to(ROOT)))
if report["upstream_cases"]["c"] != report["upstream_cases"]["rust"]:
    raise ValueError("Different upstream test execution sequence")
(REPORTS/"scheduling.json").write_text(json.dumps(report, indent=2)+"\n")
print("PASS identical 17-event traces in native and three ARM configurations, 35 upstream cases, both guard failures")
