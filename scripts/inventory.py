#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Index the pinned sources and actual board object files. Run after audit.py."""
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
from common import LOCK, REPORTS, ROOT, TOOLS, env, project, built_objects

CORE = ROOT/"repos/apache-mynewt-core"
KERNEL = "kernel/os/"
SRC = KERNEL+"src/"
# Expected migration boundary and per-module ABI/unsafe review items.
PLAN = {
    "endian": ("M6 complete", "Byte order and unaligned buffers", "Byte loads, stores and caller-owned overlapping or interior pointers.", "core-check unaligned 16/24/32/64-bit accesses, byte order and overlapping swap"),
    "os": ("M6 complete", "Initialization, idle, main and reboot", "Static stacks and task addresses, init stages, OS-start flag, optional watchdog callbacks.", "smoke, Blinky, native suite startup"),
    "os_callout": ("M3 complete", "Tick-ordered callout queue", "Embedded event, TAILQ backlinks, reset/cancel races, enqueue in tick context.", "upstream callout and eventq, shared simultaneous expiry, rearm/cancel during dispatch, pending event cancellation and SysView order"),
    "os_cputime": ("M6 complete", "Hardware timer adapter", "HAL timer pointer and callback ABI, busy waits and counter width.", "core-check counter rollover, timer cancellation, error forwarding and TIMER0 IRQ"),
    "os_cputime_1mhz": ("M6 complete", "1 MHz conversion branch", "Header inlines and out-of-line ns conversions must use the same frequency.", "core-check conversion/drop-through cases"),
    "os_cputime_high": ("optional", "Higher-frequency conversion branch", "Frequency-dependent scaling and integer rounding.", "outside selected frequency"),
    "os_cputime_pwr2": ("optional", "Power-of-two frequency conversion branch", "Shift count derives from the selected frequency.", "outside selected frequency"),
    "os_dev": ("M6 complete", "Device registry and lifecycle", "STAILQ order, driver-owned objects, open reference count and callbacks.", "core-check staged and immediate init, critical failure, device ordering, open/suspend/resume"),
    "os_error": ("M6 complete", "Kernel-to-system error translation", "Check target enum widths and default mapping.", "core-check conversion/drop-through cases"),
    "os_eventq": ("M4 complete", "Event queues, ownership and polling", "STAILQ head points to the last next slot. Callbacks run in consuming task.", "upstream eventq/callout, TIMER0 multi-queue posting, duplicates, cancellation/reblock, debug, monitor and SysView"),
    "os_heap": ("M6 complete", "Kernel heap wrappers", "Mutex protects the original libc allocator when scheduling has started.", "core-check libc allocate/reallocate/free"),
    "os_mbuf": ("M5 complete", "Packet buffers, chains and message queues", "Adjacent packet header, interior data pointers, partial failure and chain cleanup.", "upstream mbuf/msys, seeded C chain stress, packet macros, partial allocation and callbacks"),
    "os_mempool": ("M5 complete", "Block pools and registry", "Alignment and free counts, anonymous free-list head, extended put callback, with optional guards.", "upstream mempool/mbuf/msys, LIFO model, low-water mark, guards, poison and callback refusal"),
    "os_msys": ("M5 complete", "Size-ordered pool registry", "Caller-owned pools, generated backing arrays, optional sanity callback.", "upstream msys, size ties, scarcity, two configured pools and sanity thresholds"),
    "os_mutex": ("M4 complete", "Mutex pend/release", "Recursive owner, wait-list order and priority inheritance/restoration across a switch.", "upstream mutex, inversion, timeout during inheritance, recursive release, direct handoff ahead of a ready medium task"),
    "os_sanity": ("M6 complete", "Periodic sanity checks", "SLIST registration, timestamps, check-in callback and lock lifetime.", "core-check recursive checkin, LIFO callbacks and signed deadline assertion"),
    "os_sched": ("M2 complete", "Ready/sleep queues and switch hook", "C-visible heads, first saved-SP word, wait-object links, tick wrap and nested suspend.", "indirect mutex, sem, eventq, callout. Shared task-order tests on ARM and native"),
    "os_sem": ("M4 complete", "Token count and waiter wakeups", "First-field wait queue, timeout codes, interrupt mask restoration.", "upstream sem, 16-bit wrap, finite and indefinite waits, same-priority FIFO after donation, direct handoff"),
    "os_stacktrace": ("M6 conditional", "Crash stack address scanning", "BSP RAM bounds and linker text symbols before dereferencing a saved SP.", "core-check and core-check-opt enable this on ARM; native upstream selftest compiles the diagnostic"),
    "os_task": ("M3 complete", "Task creation, removal and statistics", "Caller stack, function pointer, intrusive membership, TCB union and stack fill.", "native suites, C fixed-stack lifecycle, ID and stats, startup/trace and hardware-timer preemption"),
    "os_time": ("M3 complete", "Tick time, wall clock and listeners", "Wrapping 32-bit arithmetic, callback list mutation, time conversion sentinels.", "upstream time/callout/eventq, signed-half and full tick wrap, UTC carry, listener order and tickless wake")
}


def call(args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs)


def tracked(repo, *paths):
    return call(["git", "-C", repo, "ls-files", *paths]).splitlines()


def source_index():
    paths = tracked(CORE, "kernel/os")
    srcs = [p for p in paths if Path(p).suffix.lower() in (".c", ".h", ".s")]
    ctags = TOOLS/"ctags/usr/bin/ctags-universal"
    e = dict(env(), LD_LIBRARY_PATH=str(TOOLS/"ctags/usr/lib/x86_64-linux-gnu"))
    lines = call([ctags, "--options=NONE", "--output-format=json", "--fields=+nKSt",
                  "--langmap=C:+.h", "--fields-C=+{properties}", "--kinds-C=+px", "--if0=yes",
                  "-f", "-", *srcs], cwd=CORE, env=e)
    by_file = defaultdict(list)
    for line in lines.splitlines():
        tag = json.loads(line)
        if tag.get("_type") == "tag":
            by_file[tag["path"]].append({k: tag[k] for k in
                ("name", "kind", "line", "signature", "typeref", "scope", "file", "properties") if k in tag})
    inventory = {}
    for p in paths:
        raw = (CORE/p).read_text()
        # Preserve the spelling of multi-line preprocessor guards.
        content = re.sub(r"\\\n\s*", " ", raw)
        guards = re.findall(r"^\s*#\s*(?:if|elif|ifdef|ifndef)\s+([^\n]+)", content, re.M)
        record = dict(tags=by_file[p], guards=sorted(set(x.strip() for x in guards)),
                      settings=sorted(set(re.findall(r"MYNEWT_VAL(?:_CHOICE)?\((\w+)", raw))),
                      includes=re.findall(r'^\s*#\s*include\s+[<"]([^">]+)', raw, re.M))
        if Path(p).suffix.lower() == ".s":
            record["assembler_globals"] = sorted(set(re.findall(r"^\s*\.glob(?:al|l)\s+(\w+)", raw, re.M)))
            record["assembler_weak"] = sorted(set(re.findall(r"^\s*\.weak\s+(\w+)", raw, re.M)))
        if p.endswith(".yml"):
            record["newt_sections"] = re.findall(r"^([\w.]+):", raw, re.M)
            record["package_references"] = sorted(set(re.findall(r"@apache-mynewt-core/[\w/-]+", raw)))
            record["settings"] = sorted(set(record["settings"]) | set(re.findall(r"^    ([A-Z][A-Z0-9_]+):", raw, re.M)))
        if "/selftest/" in p:
            record["tests"] = re.findall(r"^TEST_(?:CASE|SUITE)(?:_SELF)?\((\w+)\)", raw, re.M)
            role = "upstream native selftest"
        elif p.startswith(SRC) and Path(p).stem in PLAN:
            role = PLAN[Path(p).stem][0]
        elif "/arch/" in p:
            arch = p.split("/arch/")[1].split("/")[0]
            role = {"cortex_m4": "retained Cortex-M4 port", "sim": "native evidence port",
                    "common.h": "shared architecture ABI"}.get(arch, "outside selected architecture")
        elif p.endswith(".h"):
            role = "retain C header, inlines and macros"
        else:
            role = "retain Newt package/configuration metadata"
        record["disposition"] = role
        inventory[p] = record
    return inventory


def describe_objects(work, inventory, ownership):
    snapshots = {}
    for name in sorted(key[2:] for key in ownership if key.startswith("c/")):
        target = "unittest/kernel_os_selftest" if name == "selftest" else name
        base = work/"bin/targets"/target
        units = {}
        for obj in built_objects(base):
            src = Path(str(obj)+".cmd").read_text().splitlines()[-1]
            units[str(obj.relative_to(base))] = src
        if not units:
            raise ValueError("No compiled sources for "+name)
        snapshots[name] = units
    by_source = {}
    for obj, src in snapshots["smoke"].items():
        if not src.startswith("repos/apache-mynewt-core/"+SRC):
            continue
        path = work/"bin/targets/smoke"/obj
        nm = call(["arm-none-eabi-nm", "-P", path])
        groups = defaultdict(list)
        for row in nm.splitlines():
            sym, kind, *_ = row.split()
            groups[kind].append(sym)
        # These are the actual translation-unit inputs known to GCC, including indirect headers.
        deps = path.with_suffix(".d").read_text().replace("\\\n", " ").split(":", 1)[1].split()
        short = src.split("repos/apache-mynewt-core/")[1]
        record = inventory[short]
        record["object"] = obj
        record["object_symbols"] = dict(sorted(groups.items()))
        record["compiled_headers"] = sorted({d for d in deps if d.endswith(".h")})
        record["live_globals"] = sorted(s for s, owner in ownership["c/smoke"]["owners"].items()
                                        if owner.endswith("("+path.name+")"))
        by_source[short] = record
    return snapshots, by_source


def inbound_relocations(work, units, names):
    inbound = defaultdict(set)
    for obj, src in units.items():
        data = call(["arm-none-eabi-objdump", "-r", work/"bin/targets/smoke"/obj])
        section = ""
        for line in data.splitlines():
            match = re.match(r"RELOCATION RECORDS FOR \[(.+)\]:", line)
            if match:
                section = match[1]
            elif section.startswith((".text", ".data", ".rodata", ".isr_vector")):
                parts = line.split()
                if len(parts) != 3 or not parts[1].startswith("R_ARM"):
                    continue
                sym = re.sub(r"^\.(?:text|bss|data|rodata)\.", "", parts[2]).split("+")[0]
                if sym in names:
                    inbound[sym].add((src, section, parts[0], parts[1]))
    return {k: sorted(v) for k, v in sorted(inbound.items())}


def references(names):
    # An address taken in a callback table is also a caller dependency. Record
    # lexical occurrences across the whole core in addition to active relocs.
    tokens = re.compile(r"\b(?:"+"|".join(map(re.escape, sorted(names)))+r")\b")
    # Strip comments/string literals while preserving input line numbers.
    ignored = re.compile(r'/\*[\s\S]*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
    refs = defaultdict(dict)
    for p in tracked(CORE):
        if Path(p).suffix.lower() not in (".c", ".cpp", ".h", ".s"):
            continue
        raw = (CORE/p).read_text(errors="replace")
        if not tokens.search(raw):
            continue
        clean = ignored.sub(lambda m: "\n"*m[0].count("\n")+" ", raw)
        for i, line in enumerate(clean.splitlines(), 1):
            for name in set(tokens.findall(line)):
                refs[name].setdefault(p, []).append(i)
    return refs


def codes(items):
    return ", ".join("`"+x+"`" for x in items) or "—"


def render(inventory, modules, actual, calls):
    out = ["# Kernel migration inventory", "",
           "Baseline `"+LOCK["repositories"]["apache-mynewt-core"][1]+"`. The reference target is PCA10056 C smoke, debug. "
           "The object tables describe the pristine C baseline. The M6 PCA10056 candidate replaces all compiled C algorithms in kernel/os with Rust. Its kernel archive contains HAL_CM4.s and SVC_Table.s. The native simulator uses its original host ABI adapter. [M6 deployment and unsafe boundaries](M6-AUDIT.md).", "",
           "The source index covers every Git-tracked file in `kernel/os`. It records declarations, signatures, macros, "
           "static inline functions, includes, configuration guards, assembly labels and selftest definitions. "
           "The compiled-source index covers whole targets, including generated code. [File index](../artifacts/m6/kernel-inventory.json) · "
           "[Actual compilation units](../artifacts/m6/compiled-sources.json)", "",
           "The relocation index lists the referring translation unit, section (usually the calling function), instruction offset and relocation type. "
           "It includes callback addresses and data references before section garbage collection. The source-reference index includes declarations "
           "and uses in inactive configurations. Indirect runtime dispatch can have several targets. [Relocations](../artifacts/m6/kernel-relocations.json) · "
           "[Core source references](../artifacts/m6/kernel-references.json) · [Final ELF providers](../artifacts/m6/ownership.json)", "",
           "## Module and ABI review", "", "| Source | Planned phase | Interface and unsafe review | Test coverage |",
           "|---|---|---|---|"]
    for p in sorted(modules):
        stem = Path(p).stem
        if stem in PLAN:
            phase, role, check, tests = PLAN[stem]
            out.append(f"| `{Path(p).name}` | {phase} | {role}. {check} | {tests} |")
    out.extend(["", "## PCA10056 objects", "",
                "Each entry below has a compiled object in the kernel archive. A dash in the live list means the final smoke ELF "
                "has no allocated global from that object. GCC can also remove static or inline definitions. "
                "Headers and conditional alternatives remain indexed even when the object exports nothing."])
    for p, m in sorted(modules.items()):
        syms = m["object_symbols"]
        funcs = syms.get("T", [])
        variables = sorted(s for k in "BDGSR" for s in syms.get(k, []))
        weak = sorted(s for k in "WVwv" for s in syms.get(k, []))
        absent = sorted({t["name"] for t in m["tags"] if t["kind"] in ("function", "variable")
                         and not t.get("file")} - set(funcs+variables+weak))
        asm_symbols = sorted(s for k in "NA" for s in syms.get(k, []))
        callers = {src for s in funcs+variables+weak+asm_symbols for src, section, off, kind in calls.get(s, [])
                   if not src.endswith("/"+p)}
        header = sorted({h.split(KERNEL, 1)[1] for h in m["compiled_headers"] if KERNEL in h})
        out += ["", "### "+p[len(KERNEL):], "",
                "- Exported functions "+codes(funcs)+".",
                "- External data "+codes(variables)+". Weak symbols "+codes(weak)+".",
                "- Non-allocated or absolute assembler symbols "+codes(asm_symbols)+".",
                "- File-local data "+codes(sorted(s for k in "bdgrs" for s in syms.get(k, [])))+".",
                "- Undefined object references "+codes(syms.get("U", []))+".",
                "- Retained globals "+codes(m["live_globals"])+".",
                "- Additional source-level function/data definitions "+codes(absent)+".",
                "- Source conditions "+codes(m["guards"])+".",
                "- Referring translation units "+codes(sorted(s.replace("repos/apache-mynewt-core/", "") for s in callers))+".",
                "- Target kernel headers "+codes(header)+"."]
    out += ["", "## Architecture and packages", "",
            "The original C baseline selects `os_arch_arm.c`, `os_fault.c`, `m4/HAL_CM4.s` and `m4/SVC_Table.s`. "
            "In M6 Rust owns stack construction, vector and exception priority policy, mask transitions, clock startup and fault dispatch. The two original assembly objects retain exception entry/return and the SVC table. "
            "PendSV loads/stores the first TCB word and saves R4–R11. The selected soft-float path omits the conditional S16–S31 block. "
            "The native test port uses its own `os_arch.c`, stack-frame assembly, host signal masks and `kernel/sim`. "
            "The remaining architecture families are outside this configuration.", "",
            "`kernel/os/pkg.yml` depends on sys/sys, sys/sysdown, sys/sysinit and util/mem and requests the console API. "
            "OS_CLI, OS_COREDUMP, BSP_SIMULATED, OS_SYSVIEW and OS_CRASH_LOG add package dependencies. "
            "The package registers os_pkg_init at OS_SYSINIT_STAGE. Nordic startup, CMSIS, HAL, the board and libc remain separate packages.", "",
            "| Architecture | Source files | Architecture headers |", "|---|---|---|"]
    archs = sorted({p.split("/arch/")[1].split("/")[0] for p in inventory if "/arch/" in p and not p.endswith("/common.h")})
    for arch in archs:
        paths = sorted(p for p in inventory if "/arch/"+arch+"/" in p)
        out.append(f"| {arch} | {codes(p.split('/arch/'+arch+'/')[1] for p in paths if '/src/' in p)} | "
                   f"{codes(p.split('/arch/'+arch+'/')[1] for p in paths if '/include/' in p)} |")
    out += ["", "The following entries complement the four Cortex-M4 object records above. Source-level names can be conditional. "
            "The sim sources are compiled in the native targets. Other listed ports have source coverage only. "
            "Weak assembler directives can declare references or definitions.", "",
            "| Other architecture source | External C definitions / assembler globals | Weak assembler directives |",
            "|---|---|---|"]
    for p, m in sorted(inventory.items()):
        if p.startswith(SRC+"arch/") and p not in modules:
            public = {t["name"] for t in m["tags"] if t["kind"] in ("function", "variable") and not t.get("file")}
            out.append(f"| `{p[len(SRC):]}` | {codes(sorted(public | set(m.get('assembler_globals', []))))} | "
                       f"{codes(m.get('assembler_weak', []))} |")
    out += ["", "## Headers and tests", "", "Architecture-neutral public/private header inventory and the number of source-level macros and inline definitions follow. "
            "Anonymous queue members are expanded for the selected target by bindgen. The JSON index retains header structures, fields and API signatures.", "",
            "| Header | Macros | Inline bodies |", "|---|---:|---:|"]
    for p, m in sorted(inventory.items()):
        if p.endswith(".h") and "/selftest/" not in p and ("/arch/" not in p or p.endswith("/arch/common.h")):
            tags = m["tags"]
            out.append(f"| `{p[len(KERNEL):]}` | {sum(t['kind']=='macro' for t in tags)} | "
                       f"{sum('inline' in t.get('properties','') and t['kind']=='function' for t in tags)} |")
    out += ["", "The native runner calls the mempool, mutex, sem, mbuf, msys, eventq, callout and time suites in that order. "
            "It uses signal and timer reset support between cases. The following are the actual source paths, including setup and private headers.", "",
            "| Selftest file | Case or suite definitions |", "|---|---|"]
    for p,m in sorted(inventory.items()):
        if "/selftest/" in p:
            out.append(f"| `{p.split('/selftest/')[1]}` | {codes(m['tests'])} |")
    (ROOT/"docs/MODULES.md").write_text("\n".join(out)+"\n")


def main():
    work = project("c")
    inventory = source_index()
    ownership = json.loads((REPORTS/"ownership.json").read_text())
    actual, modules = describe_objects(work, inventory, ownership)
    names = {s for m in modules.values() for k, syms in m["object_symbols"].items() if k in "TBDGRSWV" for s in syms}
    names.update(s for m in inventory.values() for key in ("assembler_globals", "assembler_weak") for s in m.get(key, []))
    names.update(t["name"] for p,m in inventory.items() if p.startswith(SRC) and p.endswith(".c")
                 for t in m["tags"] if t["kind"] in ("function", "variable") and not t.get("file"))
    calls = inbound_relocations(work, actual["smoke"], names)
    for basename, data in (("kernel-inventory", inventory), ("compiled-sources", actual),
                           ("kernel-relocations", calls), ("kernel-references", references(names))):
        (REPORTS/f"{basename}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False)+"\n")
    render(inventory, modules, actual, calls)
    print(f"Indexed {len(inventory)} tracked files, {len(modules)} target kernel objects, {len(names)} identifiers.")

if __name__ == "__main__":
    main()
