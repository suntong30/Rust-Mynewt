#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Trace final M6 Newt C/assembly units to pinned source and allocated map entries."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from audit import POLICY, TARGETS, require, symbols, output
from common import ROOT, REPORTS, project

# Keep input sections of all kinds, including interrupt vectors, RTT and NOLOAD.
inputs = re.compile(r"^ (\.\S+)\s+0x([\da-fA-F]+)\s+0x([\da-fA-F]+) (\S+)$", re.M)
labels = re.compile(r"^\s+0x([\da-fA-F]+)\s+([\w.$]+)$")
parser = argparse.ArgumentParser()
parser.add_argument("targets", nargs="*")
targets = parser.parse_args().targets or TARGETS
if not set(targets) <= set(TARGETS):
    parser.error("unknown audit target")
work = project("rust")
cwork = project("c")
report = {}
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

for target in targets:
    arch = "native" if target.endswith("-native") or target == "selftest" else "arm"
    base = work/"bin/targets"/("unittest/kernel_os_selftest" if target=="selftest" else target)
    elf, = base.glob("app/**/*.elf")
    units = json.loads((REPORTS/"builds/rust"/target/"compiled.json").read_text())
    static_archives = {a.parent:a for a in (base/"app").rglob("*.a")}
    providers = {}
    sources = {}
    for rel, unit in units.items():
        obj = base/rel
        path = Path(unit["source"])
        entry = dict(source=str(path), sha256=digest(work/path), object=rel, mapped_bytes=0, elf_symbols=[])
        sources[rel] = entry
        providers[str(obj)] = entry
        archive = next((static_archives[p] for p in obj.parents if p in static_archives), None)
        if archive is not None:
            member = f"{archive}({obj.name})"
            require(member not in providers, f"Ambiguous member: {member}")
            providers[member] = entry

    maptext = Path(str(elf)+".map").read_text().split("Linker script and memory map",1)[1]
    final = symbols("arm-none-eabi-nm" if arch=="arm" else "nm",elf)
    for section in inputs.finditer(maptext):
        sec, lo, length, origin = section.groups()
        if origin not in providers or sec.startswith((".debug", ".comment", ".ARM.attributes", ".note.GNU-stack")):
            continue
        entry = providers[origin]
        entry["mapped_bytes"] += int(length,16)
        pos = section.end()+1
        while pos < len(maptext):
            end = maptext.find("\n",pos)
            match = labels.fullmatch(maptext[pos:end])
            if not match: break
            addr, sym = match.groups()
            if sym in final and final[sym][1] == int(addr,16):
                entry["elf_symbols"].append(sym)
            pos=end+1

    kernel_prefix = "repos/apache-mynewt-core/kernel/os/src/"
    kernel = {e["source"][len(kernel_prefix):] for e in sources.values() if e["source"].startswith(kernel_prefix)}
    require(kernel == set(POLICY["core_residual"][arch]), f"{target}: {kernel}")
    adapter_sources = {e["source"] for e in sources.values() if e["source"].startswith("integration/")}
    adapters = POLICY["allowed_platform_symbols"][arch]
    require(adapter_sources == {"integration/marker/src/"+s for s in adapters}, "Unlisted platform adapter")
    for rel, entry in sources.items():
        name = Path(entry["source"]).name
        if entry["source"] in adapter_sources:
            exports = symbols("arm-none-eabi-nm" if arch=="arm" else "nm",base/rel)
            require(set(exports)==set(adapters[name]), f"{target}: unexpected adapter definition in {name}")
            expected = set(exports) & set(final)
            require(expected == set(entry["elf_symbols"]), f"{target}: adapter map mismatch for {name}: {expected-set(entry['elf_symbols'])}")
        entry["elf_symbols"].sort()

    # Compare actual ABI-affecting switches with the original os.c compile, independently
    # of the generated syscfg digest. The selection changes private source include dirs.
    cref, = (cwork/base.relative_to(work)).glob("app/@apache-mynewt-core/kernel/os/**/os.o.cmd")
    rustref, = base.glob("app/integration/marker/**/core_platform.o.cmd")
    def abi_flags(recipe, root):
        argv = recipe.read_text().splitlines()
        return [a.replace(str(root),"WORK") for a in argv[:argv.index("-MMD")]
                if a not in ("-Iintegration/marker/src","-Irepos/apache-mynewt-core/kernel/os/src",
                             "-Irepos/apache-mynewt-core/kernel/os/src/arch/"+("sim" if arch=="native" else "cortex_m4"))]
    require(abi_flags(cref,cwork)==abi_flags(rustref,work), f"{target}: baseline and oracle C flags differ")
    report[target] = dict(elf_sha256=digest(elf), kernel_sources=sorted(kernel),
                          abi_compile_args_match=True, units=list(sources.values()))
destination = REPORTS if targets == TARGETS else REPORTS/"subsets"/("-".join(targets))
destination.mkdir(parents=True,exist_ok=True)
(destination/"residual-sources.json").write_text(json.dumps(report,indent=1)+"\n")
print(f"PASS {len(report)} candidate source/object/map and adapter allowlists; original GCC ABI flags match")
