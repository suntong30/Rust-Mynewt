#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Drive both real Newt native kernels from one Rust ABI test workload."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from audit import input_sections, symbols
from common import ROOT, REPORTS, env, project


def run(args, cwd, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, env=env(), **kwargs)


def main():
    results = {}
    work = {v:project(v) for v in ("c","rust")}
    bases = {v:w/"bin/targets/memory-native" for v,w in work.items()}
    for v in work:
        run([ROOT/"scripts/run.py",v,"memory-native"],ROOT)
    configs = [next((b/"generated/include").rglob("syscfg.h")).read_bytes() for b in bases.values()]
    if configs[0] != configs[1]:
        raise ValueError("Native contract test configs differ")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        lib = scratch/"libcontracts.so"
        # The shared object imports the real executable's C symbols. std is
        # host-only and the Rust FFI harness always aborts on assertion failure.
        subprocess.run(["rustc","--edition=2024","--crate-type=cdylib","-C","panic=abort","-C","opt-level=2",
            ROOT/"rust/native/contracts.rs","-o",lib],check=True,
            env=dict(env(),MYNEWT_RUST_BINDINGS=str(bases["rust"]/"rust-abi/bindings.rs")))
        for v, base in bases.items():
            original, = base.glob("app/apps/memory/*.elf.cmd")
            args = original.read_text().splitlines()
            exe = scratch/v
            args[args.index("-o")+1] = str(exe)
            linkmap = exe.with_suffix(".map")
            args[args.index("-Wl,-Map=%.map")] = "-Wl,-Map="+str(linkmap)
            cc, = base.glob("app/apps/memory/**/main.o.cmd")
            flags = cc.read_text().splitlines()
            obj = scratch/(v+".o")
            run(flags[:flags.index("-MMD")]+["-c",ROOT/"rust/native/entry.c","-o",obj],work[v])
            pos = args.index("-Wl,--start-group")
            args[pos:pos] = ["-Wl,--wrap=mynewt_main","-Wl,--export-dynamic",str(obj),str(lib)]
            run(args,work[v],stdout=subprocess.DEVNULL)
            table = symbols("nm",exe)
            sections = list(input_sections(linkmap.read_text()))
            providers = {}
            for symbol in ("os_sched_resort","os_memblock_get","os_mbuf_append"):
                addr = table[symbol][1]
                origins = {src for lo,hi,src,_ in sections if lo <= addr < hi}
                if len(origins) != 1:
                    raise ValueError(f"Ambiguous {v} {symbol} {origins}")
                src, = origins
                required = "librust_mynewt_kernel.a(" if v=="rust" else "kernel_os.a("
                if required not in src:
                    raise ValueError(f"{symbol} unexpected provider {src}")
                providers[symbol] = os.path.basename(src)
            proc = run([exe],scratch,text=True,stdout=subprocess.PIPE,timeout=25)
            match = re.search(r"^rust-kernel-contracts ([0-9a-f]{8})$",proc.stdout,re.M)
            if not match:
                raise ValueError(f"{v} native workload did not complete: {proc.stdout[-600:]}")
            results[v] = dict(digest=match.group(1),providers=providers,resorts=1024,packet_scenarios=81)
    if results["c"]["digest"] != results["rust"]["digest"]:
        raise ValueError("Rust-driven workload differs between the two kernels")
    outfile = REPORTS/"rust-native-contracts.json"
    outfile.write_text(json.dumps(results,indent=2)+"\n")
    print(outfile,results["rust"]["digest"])


if __name__ == "__main__":
    main()
