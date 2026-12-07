#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare both builds, validating the ELF, GNU map, archive members and actual argv."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import struct
import tempfile
import argparse
from common import ROOT, LOCK, REPORTS, project, env, built_objects, STAGE, STAGES

POLICY = json.loads((ROOT/"abi/ownership.json").read_text())
MODULES = POLICY["modules"]
if {Path(src).with_suffix(".o").name for src in MODULES} != set(POLICY["replaced_c_providers"]):
    raise ValueError("C denylist differs from migrated module inventory")
ACTIVE = ["os_sched.c"] + ["os_"+m+".c" for m in STAGES[:STAGES.index(STAGE)+1] if m != "core"]
FUNCTIONS = {s for m in ACTIVE for s in MODULES[m]["functions"]}
DATA = {s for m in ACTIVE for s in MODULES[m]["data"]}
MIGRATED = FUNCTIONS | DATA
def exports(module):
    return set(MODULES[module]["functions"] + MODULES[module]["data"])
SCHED = exports("os_sched.c")
LIFECYCLE = set().union(*(exports("os_"+m+".c") for m in ("task","time","callout"))) & MIGRATED
IPC = set().union(*(exports("os_"+m+".c") for m in ("sem","mutex","eventq"))) & MIGRATED
MEMORY = MIGRATED - SCHED - LIFECYCLE - IPC
CORE = POLICY["core_modules"] if STAGE == "core" else {}
def core_sources(arm):
    return {m for m in CORE if not m.startswith("arch/") or arm}

def expected_core(module, stacktrace, rtc=False):
    spec = CORE[module]
    exports = set(spec["functions"] + spec["data"] + (spec.get("stacktrace_functions", []) if stacktrace else []))
    if rtc:
        exports.difference_update(spec.get("rtc_omit", []))
        exports.update(spec.get("rtc_functions", []))
    return exports

TARGETS = ("blinky", "smoke", "smoke-opt", "smoke-native", "sched", "sched-opt", "sched-native", "sched-trace", "selftest", "lifecycle", "lifecycle-opt", "lifecycle-native", "ipc", "ipc-opt", "ipc-native", "memory", "memory-opt", "memory-native")
if CORE:
    TARGETS += ("core-check", "core-check-opt", "core-check-native")
BUILDS = REPORTS/"builds"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def output(*cmd, **kwargs):
    return subprocess.check_output(cmd, env=env(), text=True, **kwargs)


def symbols(nm, file):
    table = {}
    for line in output(nm, "-g", "--defined-only", "-P", file).splitlines():
        name, kind, *fields = line.split()
        if kind in "BDGRSTVW":
            table[name] = (kind, int(fields[0], 16))
    return table


def input_sections(link_map):
    """Only allocated input ranges after GNU ld's discarded-section listing."""
    live = link_map.split("Linker script and memory map", 1)[1]
    pattern = r"^ (\.(?:text|data|rodata|bss|isr_vector|noinit|ARM)[^\s]*)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+) (.+)$"
    # Keep the explicit symbol line as well as its enclosing input section.
    # A zero-byte assembler label can share an address with the next input.
    entry = re.compile(pattern, re.M)
    for match in entry.finditer(live):
        section, start, size, origin = match.groups()
        lo = int(start, 16)
        hi = lo + int(size, 16)
        names = {}
        pos = match.end() + 1
        while True:
            item = re.compile(r" +0x([0-9a-f]+) +([\w.$]+)\s*$").fullmatch(
                live[pos:live.find("\n", pos)])
            if not item:
                break
            names[item[2]] = int(item[1], 16)
            pos = live.find("\n", pos) + 1
        yield lo, hi, origin.strip(), names


def compile_units(work, base):
    sources = {}
    for obj in built_objects(base):
        cmd = Path(str(obj)+".cmd").read_text().splitlines()
        src = cmd[-1]
        require((work/src).is_file(), f"Missing compile input {src}")
        require(obj.is_file(), f"Missing object {obj}")
        key = str(obj.relative_to(base))
        sources[key] = dict(source=src, argv=[s.replace(str(work)+"/", "") for s in cmd])
    return dict(sorted(sources.items()))


def layout_at_reset(prefix, elf, syms, arm, heads=("g_os_run_list", "g_os_sleep_list")):
    # Read the initialized bytes, before any C sysinit can repair the heads.
    sections = output(prefix+"objdump", "-h", elf)
    start = int(re.search(r"^\s*\d+\s+\.data\s+\w+\s+([0-9a-f]+)", sections, re.M)[1], 16)
    with tempfile.TemporaryDirectory() as scratch:
        raw = Path(scratch)/"data.bin"
        subprocess.run([prefix+"objcopy", "-O", "binary", "-j", ".data", elf, raw], check=True)
        data = raw.read_bytes()
    result = {}
    for name in heads:
        addr = syms[name][1]
        first, tail = struct.unpack_from("<II" if arm else "<QQ", data, addr - start)
        require(first == 0 and tail == addr, f"{name} has invalid static tail slot")
        result[name] = dict(address=hex(addr), first=hex(first), last=hex(tail))
    return result


def private_storage(nm, elf, sections, name, archive_member, kind="b"):
    # The C default queue is file-private. Its Rust counterpart also needs BSS
    # storage with one stable address, even though neither name is a C export.
    table = output(nm, "-P", "-S", "-C", "--defined-only", elf)
    entries = [line.split() for line in table.splitlines() if line.startswith(name+" ")]
    require(len(entries) == 1 and entries[0][1] == kind, f"Missing private {kind} object {name}")
    address, size = (int(word, 16) for word in entries[0][2:4])
    origins = {origin for lo, hi, origin, _ in sections if lo <= address and address+size <= hi}
    require(size > 0 and origins == {archive_member}, f"{name}: unexpected storage provider {origins}")
    return dict(symbol=name, address=hex(address), bytes=size, provider=archive_member.split("/")[-1])


def audit(variant, name, work=None, builds=BUILDS):
    work = work or project(variant)
    base = work/"bin/targets"/("unittest/kernel_os_selftest" if name == "selftest" else name)
    elf, = base.glob("app/**/*.elf")
    arm = name != "selftest" and not name.endswith("-native")
    prefix = "arm-none-eabi-" if arm else ""
    nm, ar = prefix+"nm", prefix+"ar"
    candidate = variant == "rust"
    archive, = base.glob("app/@apache-mynewt-core/kernel/os/*.a")
    require(archive.name == POLICY["kernel_package"], str(archive))
    kern_src = work/"repos/apache-mynewt-core/kernel/os/src"
    require(kern_src.resolve() == (ROOT/"repos/apache-mynewt-core/kernel/os/src").resolve(), "Kernel checkout mismatch")
    cfg = (base/"generated/include/syscfg/syscfg.h").read_text()
    selftest = bool(re.search(r"^#define MYNEWT_VAL_SELFTEST 1$", cfg, re.M))
    require(selftest == (name == "selftest"), f"{name}: unexpected SELFTEST selection")
    optional = set(MODULES["os_msys.c"]["selftest_functions"]) if selftest else set()
    functions = FUNCTIONS | (optional if "os_msys.c" in ACTIVE else set())
    active_core = core_sources(arm)
    stacktrace = bool(re.search(r"^#define MYNEWT_VAL_OS_CRASH_STACKTRACE 1$", cfg, re.M))
    rtc = bool(re.search(r"^#define MYNEWT_VAL_OS_CPUTIME_FREQ 32768$", cfg, re.M))
    active = set(ACTIVE) | active_core
    functions |= {s for m in active_core for s in expected_core(m, stacktrace, rtc) - set(CORE[m]["data"])}
    data = DATA | {s for m in active_core for s in CORE[m]["data"]}
    migrated = functions | data
    members = output(ar, "t", archive).splitlines()
    allowed = set(POLICY["allowed_common_c"] + POLICY["allowed_arch"]["arm" if arm else "native"])
    allowed.update(set(MODULES) - (set(ACTIVE) if candidate else set()))
    if candidate and CORE:
        allowed -= active_core
        require(allowed == set(POLICY["core_residual"]["arm" if arm else "native"]), "M6 residual allowlist")
    expected_members = sorted(Path(p).stem+".o" for p in allowed)
    require(sorted(members) == expected_members,
            f"Unexpected kernel archive members in {variant}/{name}: "
            f"extra={sorted(set(members)-set(expected_members))}, missing={sorted(set(expected_members)-set(members))}, "
            f"found={len(members)}, expected={len(expected_members)}")
    compiled = compile_units(work, base)
    app_hashes = {}
    if name.startswith(("memory", "core-check")):
        fixture = "memory" if name.startswith("memory") else "core_test"
        # Same C fixture must actually have been rebuilt on both sides, including
        # its static data, even if the compiler arguments have stayed identical.
        with tempfile.TemporaryDirectory() as tmp:
            stripped = Path(tmp)/"fixture.o"
            for obj, unit in compiled.items():
                if unit["source"].startswith(f"apps/{fixture}/src/"):
                    subprocess.run([prefix+"objcopy", "--strip-debug", base/obj, stripped], check=True)
                    app_hashes[unit["source"]] = sha(stripped.read_bytes())
        expected_files = {"apps/memory/src/main.c", "apps/memory/src/trace.c"} if fixture == "memory" else {"apps/core_test/src/main.c"}
        if arm and fixture == "core_test":
            expected_files.add("apps/core_test/src/arch/cortex_m4/registers.s")
        require(set(app_hashes) == expected_files,
                f"{name}: missing shared memory fixture objects")
    definitions, arch_hashes, archive_data = {}, {}, {}
    for src in sorted(allowed):
        obj, = archive.parent.rglob(Path(src).stem+".o")
        require((work/compiled[str(obj.relative_to(base))]["source"]).resolve() == (kern_src/src).resolve(),
                f"Wrong source for {src}")
        require(subprocess.check_output([ar, "p", archive, obj.name]) == obj.read_bytes(), f"Wrong member {obj.name}")
        exported = symbols(nm, obj)
        if src.startswith("arch/"):
            with tempfile.NamedTemporaryFile() as stripped:
                subprocess.run([prefix+"objcopy", "--strip-debug", obj, stripped.name], check=True)
                arch_hashes[src] = sha(Path(stripped.name).read_bytes())
        if not candidate and src in active:
            for line in output(nm, "-P", "-g", "-S", "--defined-only", obj).splitlines():
                fields = line.split()
                if fields[0] in data:
                    archive_data[fields[0]] = dict(bytes=int(fields[3], 16), type=fields[1])
        if src in active_core:
            require(set(exported) == expected_core(src, stacktrace, rtc), f"Unexpected pinned GCC exports {src}: {sorted(exported)}")
        if src in MODULES:
            require(set(exported) == exports(src) | (optional if src == "os_msys.c" else set()), f"Ownership policy differs from GCC exports for {src}")
        for sym in exported:
            definitions.setdefault(sym, []).append(obj.name)
    marker = POLICY["smoke_marker"]
    denied = {marker}
    if candidate:
        denied |= migrated
        for src in active:
            obj = Path(src).stem+".o"
            require(not list(archive.parent.rglob(obj)) and not list(archive.parent.rglob(obj+".cmd")), f"Candidate compiled {obj}")
        excluded = {"repos/apache-mynewt-core/kernel/os/src/"+s for s in active}
        require(not any(unit["source"] in excluded for unit in compiled.values()), "Emitted replaced C translation unit")
    all_c = output(nm, "-A", "-g", "--defined-only", *(base/p for p in compiled))
    for sym in denied:
        require(not re.search(rf"\s{re.escape(sym)}$", all_c, re.M), f"C object defines {sym}")
    mapfile = Path(str(elf)+".map")
    link_map = mapfile.read_text()
    if candidate:
        require(all(f"{archive.name}({Path(src).stem}.o)" not in link_map for src in active), "Replaced C provider in map")
    gcc_command = Path(str(elf)+".cmd").read_text().splitlines()
    link_command = gcc_command
    require(("-Wl,--undefined=memset" in gcc_command) == (arm and candidate),
            "Unexpected ARM baselibc ownership flag")
    if candidate and name == "selftest":
        link_command = json.loads((base/"rust-abi/selftest-ld.json").read_text())
    require(not any("--allow-multiple-definition" in arg or "muldefs" in arg for arg in gcc_command+link_command),
            "Duplicate definition suppression")
    sections = list(input_sections(link_map))
    final = symbols(nm, elf)
    def provider(sym):
        addr = final[sym][1]
        origins = {origin for _, _, origin, names in sections if names.get(sym) == addr}
        if not origins:
            origins = {origin for lo, hi, origin, _ in sections if lo <= addr < hi}
        require(len(origins) == 1, f"{name} {sym} at {addr:#x}: {origins}")
        return origins.pop()

    owners = {}
    for sym in sorted(definitions.keys() & final.keys()):
        origin = provider(sym)
        require(any(origin == f"{archive}({member})" for member in definitions[sym]), f"{sym}: {origin}")
        owners[sym] = origin.split("/")[-1]

    dest = builds/variant/name
    dest.mkdir(parents=True, exist_ok=True)
    cpp = base/"generated/include/syscfg/syscfg.h"
    cfg = cpp.read_bytes()
    revision = LOCK["repositories"]["apache-mynewt-core"][1]
    require(f'#define MYNEWT_VAL_REPO_HASH_APACHE_MYNEWT_CORE "{revision}"'.encode() in cfg, "Wrong syscfg core SHA")
    attrs = output(prefix+"readelf", "-hA", elf)
    evidence, measurements = {}, {}
    if candidate:
        rustlib = base/"user/pre_link/src/librust_mynewt_kernel.a"
        support = rustlib.with_name("librust_mynewt_core.a")
        member, = output(ar, "t", rustlib).splitlines()
        cargo_archive, = base.glob("cargo/*/*/librust_mynewt_kernel.a")
        obj = base/"rust-abi"/member
        require(str(rustlib) in link_command and str(support) in link_command, "Missing Rust linker input")
        for lib in (cargo_archive, rustlib):
            require(subprocess.check_output([ar, "p", lib, member]) == obj.read_bytes(), "Cargo member mismatch")
        for part in output(ar, "t", support).splitlines():
            require(part.startswith("core-") and subprocess.check_output([ar, "p", support, part]) ==
                    subprocess.check_output([ar, "p", cargo_archive, part]), "Unexpected Rust core member")
        rust_symbols = symbols(nm, obj)
        for line in output(nm, "-P", "-g", "-S", "--defined-only", obj).splitlines():
            fields = line.split()
            if fields[0] in data:
                archive_data[fields[0]] = dict(bytes=int(fields[3], 16), type=fields[1])
        if CORE:
            for sym in ("os_stacktrace",):
                require((sym in rust_symbols) == stacktrace, f"{name}: conditional Rust symbol {sym}")
            c_api = {sym for sym in rust_symbols if sym.startswith(("os_", "g_os_", "get_le", "get_be", "put_le", "put_be", "swap_"))}
            require(c_api <= migrated, f"Unexpected Rust C exports: {c_api-migrated}")
        test_exports = set(MODULES["os_msys.c"]["selftest_functions"])
        require(rust_symbols.keys() & test_exports == (optional if "os_msys.c" in ACTIVE else set()),
                f"{name}: unexpected selftest-only Rust exports")
        require(all(rust_symbols[n][0] == "T" for n in functions | {marker}), "Rust function type")
        require(all(rust_symbols[n][0] in "BD" for n in data), "Rust storage type")
        for sym in DATA & {"g_task_id", "g_os_time", "g_os_task_list", "g_callout_list", "g_os_mempool_list"}:
            require(rust_symbols[sym][0] == "B", f"{sym} must start zeroed before os_init")
        for sym in sorted((migrated | {marker}) & final.keys()):
            require(provider(sym) == f"{rustlib}({member})", f"{sym} not provided by Cargo")
            owners[sym] = f"{rustlib.name}({member})"
        if name.startswith("smoke"):
            caller, = elf.parent.rglob("main.o")
            require(re.search(rf"^{marker} U\s*$", output(nm, "-P", caller), re.M), "No strong C call")
            dis = output(prefix+"objdump", "-d", "--disassemble=mynewt_main", elf)
            call, = re.findall(r"^.*\b(?:blx?|callq?)\s+\w+ <rust_mynewt_marker>.*$", dis, re.M)
            evidence["smoke_call"] = call.strip()
        else:
            require(marker not in final, "Unexpected smoke marker in application")
        measurements = json.loads((base/"rust-abi/abi.json").read_text())
        require(measurements["syscfg_sha256"] == sha(cfg), "Stale configuration bindings")
        object_attrs = output(prefix+"readelf", "-hA", obj)
        all_attrs = [attrs, object_attrs, measurements["gcc_object_elf_attributes"]]
        if arm:
            require(all("Tag_CPU_arch: v7E-M" in a and "Tag_THUMB_ISA_use: Thumb-2" in a and
                        "Tag_ABI_VFP_args: VFP registers" not in a for a in all_attrs) and "soft-float ABI" in attrs
                    and b"#define MYNEWT_VAL_HARDFLOAT 0\n" in cfg, "Target ABI mismatch")
            handler = output(prefix+"objdump", "-d", "--disassemble=PendSV_Handler", elf)
            require(re.search(r"str\.w\s+ip, \[r1(?:, #0)?\]", handler) and
                    re.search(r"ldr\.w\s+ip, \[r2(?:, #0)?\]", handler) and
                    measurements["values"]["os_task.t_stackptr"] == 0, "PendSV saved-SP offset mismatch")
            (dest/"pendsv.txt").write_text(handler)
        else:
            require(all("ELF64" in a and "Advanced Micro Devices X86-64" in a for a in all_attrs), "Native ABI")
        require(not any("compiler_builtins" in origin for _, _, origin, _ in sections), "Rust displaced C runtime")
        evidence.update(member=member, member_sha256=sha(obj.read_bytes()), layout_checks=len(measurements["values"]))
        for f in ("abi.json", "bindings.rs", "layout.rs"):
            shutil.copyfile(base/"rust-abi"/f, dest/f)
    else:
        require(marker not in final and "librust_mynewt_kernel.a" not in link_map, "Rust in C baseline")

    if candidate and "os_eventq.c" in ACTIVE:
        default_queue = private_storage(nm, elf, sections, "rust_mynewt_kernel::eventq::MAIN",
                                            f"{rustlib}({member})")
    else:
        default_queue = private_storage(nm, elf, sections, "os_eventq_main", f"{archive}(os_eventq.o)")

    required = set(POLICY["required_core_examples"] + (POLICY["required_arm_examples"] if arm else []))
    if name == "blinky" or name.startswith(("lifecycle", "memory", "core-check")):
        required.discard("os_sem_pend")
    if name.startswith("lifecycle"):
        required.update(("os_eventq_put", "os_eventq_get", "os_cputime_timer_relative"))
    for sym in sorted(required):
        if sym in ("memcpy", "memset"):
            origin = provider(sym)
            require(origin.endswith(f"@apache-mynewt-core_libc_baselibc.a({sym}.o)"), origin)
            owners[sym] = origin.split("/")[-1]
        else:
            require(sym in owners, f"{variant}/{name} missing {sym}")
    if arm:
        require(re.search(r"^\S*/libgcc\.a\(_aeabi_uldivmod\.o\)\n[^\n]*\(__aeabi_uldivmod\)", link_map, re.M),
                "Unexpected ARM division helper")
    fixed_stacks, sections_at_boot = {}, {}
    if CORE:
        for role, cname in (("idle", "g_idle_task_stack"), ("main", "g_os_main_stack")):
            objname = f"rust_mynewt_kernel::init::{role.upper()}_STACK" if candidate else cname
            entry = private_storage(nm, elf, sections, objname,
                          f"{rustlib}({member})" if candidate else f"{archive}(os.o)")
            fixed_stacks[role] = entry
            if candidate:
                v = measurements["values"]
                require(entry["bytes"] == v[role+"_words"] * v["os_stack_t.size"] and
                        int(entry["address"], 16) % v["stack_alignment"] == 0, f"{name}: fixed {role} stack")
        if arm:
            table = output(prefix+"objdump", "-h", elf)
            for section in (".image_header", ".interrupts", ".vector_relocation", ".data", ".bss"):
                match = re.search(r"^\s*\d+\s+"+re.escape(section)+r"\s+(\w+)\s+(\w+)\s+(\w+)", table, re.M)
                require(match is not None, "Missing linker section "+section)
                size, vma, lma = (int(x, 16) for x in match.groups())
                sections_at_boot[section] = dict(size=size, vma=vma, lma=lma)
            if candidate:
                code = {sym:output(prefix+"objdump", "-d", "--disassemble="+sym, elf)
                        for sym in ("PendSV_Handler","SVC_Handler","SysTick_Handler","os_set_env","os_arch_os_start",
                                    "os_default_irq_asm","os_arch_save_sr","os_arch_restore_sr")}
                require("r4, r5, r6, r7, r8, r9, sl, fp" in code["PendSV_Handler"] and
                        "PSP, ip" in code["PendSV_Handler"] and "vstm" not in code["PendSV_Handler"] and
                        re.search(r"blx\s+ip",code["SVC_Handler"]) and
                        "timer_handler" in code["SysTick_Handler"] and "CONTROL," in code["os_set_env"] and
                        "os_set_env" in code["os_arch_os_start"] and "os_default_irq>" in code["os_default_irq_asm"]
                        and re.search(r"bic(?:\.w)?\s+r2, r3, #7",code["os_arch_os_start"])
                        and re.search(r"svc\s+0",code["os_arch_os_start"]),
                        "Unexpected Cortex-M exception contract")
                require("PRIMASK" in code["os_arch_save_sr"] and "cpsid" in code["os_arch_save_sr"] and
                        "cpsie" in code["os_arch_restore_sr"], "Unexpected selected critical section")
                (dest/"exceptions.txt").write_text("\n".join(code.values()))
    live = migrated & final.keys()
    if name.startswith("lifecycle"):
        require(LIFECYCLE <= live, f"Unexercised M3 exports: {LIFECYCLE-live}")
    if name == "lifecycle-opt":
        require(SCHED | LIFECYCLE <= live, "Missing scheduler or lifecycle export in traced ARM ELF")
    data_sizes = {}
    for line in output(nm, "-g", "-S", "--defined-only", "-P", elf).splitlines():
        fields = line.split()
        if fields[0] in data:
            data_sizes[fields[0]] = int(fields[3], 16)
    if name.startswith("ipc"):
        require(IPC <= live, f"IPC ELF missing providers: {IPC-live}")
    if name.startswith("memory"):
        require(MEMORY <= live, f"Memory ELF missing providers: {MEMORY-live}")
    if name.startswith("sched"):
        require(SCHED <= live, f"Scheduler test does not exercise all exports: {SCHED-live}")
    if selftest and "os_msys.c" in ACTIVE:
        require(optional <= live, "selftest did not link the msys registry accessor")
    reset_heads = layout_at_reset(prefix, elf, final, arm)
    registry = {}
    if name.startswith("memory") or selftest:
        rust_msys = candidate and "os_msys.c" in ACTIVE
        registry_name = "rust_mynewt_kernel::msys::POOLS" if rust_msys else "g_msys_pool_list"
        origin = f"{rustlib}({member})" if rust_msys else f"{archive}(os_msys.o)"
        registry = private_storage(nm, elf, sections, registry_name, origin, kind="d")
        address = int(registry["address"],16)
        require(registry["bytes"] == (8 if arm else 16), "msys registry size")
        reset_heads.update(layout_at_reset(prefix, elf, {"msys": ("d",address)}, arm, ("msys",)))

    files = [elf, mapfile, cpp, Path(str(elf)+".cmd")]
    if name != "selftest":
        files.append(elf.parent/"manifest.json")
    if arm:
        files.append(Path(str(elf)+".bin"))
    if candidate and name == "selftest":
        files.append(base/"rust-abi/selftest-ld.json")
    for f in files:
        shutil.copyfile(f, dest/f.name)
    (dest/"compiled.json").write_text(json.dumps(compiled, indent=2)+"\n")
    size = output(prefix+"size", elf)
    (dest/"size.txt").write_text(size)
    (dest/"elf-attributes.txt").write_text(attrs)
    report = dict(owners=owners, kernel_sources=sorted(allowed), rust_expected=sorted(migrated), excluded_sources=sorted(active) if candidate else [], compiled_units=len(compiled),
                  migrated={sym: dict(address=hex(final[sym][1]), type=final[sym][0], provider=owners[sym])
                             for sym in sorted(live)}, migrated_gc=sorted(migrated-live), reset_heads=reset_heads,
                  syscfg_sha256=sha(cfg), elf_sha256=sha(elf.read_bytes()), size=size.splitlines()[1].split()[:3],
                  archive_data=archive_data, fixed_stacks=fixed_stacks, linker_sections=sections_at_boot, global_bytes=data_sizes, default_event_queue=default_queue, msys_registry=registry, arch_object_sha256=arch_hashes, memory_app_sha256=app_hashes,
                  cargo=evidence, map=str((dest/mapfile.name).relative_to(ROOT)))
    return report, compiled, gcc_command, measurements


def shared_arguments(variant, compiled, link_cmd, work=None):
    work = str(work or project(variant))+"/"
    units = {p: entry for p, entry in compiled.items()
             if entry["source"] not in ({"repos/apache-mynewt-core/kernel/os/src/"+m for m in set(ACTIVE) | set(CORE)} | {"integration/marker/src/core_platform.c", "integration/marker/src/sched_platform.c", "integration/marker/src/callout_trace.c"})}
    additions = ("user/pre_link/src/librust_mynewt_kernel.a", "user/pre_link/src/librust_mynewt_core.a",
                 "app/integration/marker/integration_marker.a", "integration/marker/native-abort.ld",
                 "-Bintegration/marker/selftest-tools/")
    args = [a.replace(work, "") for a in link_cmd if not a.endswith(additions)
            and not (variant == "rust" and a == "-Wl,--undefined=memset")]
    return units, args


def main():
    results, layouts = {}, {}
    parser = argparse.ArgumentParser()
    parser.add_argument("targets", nargs="*", help="audit a subset of built targets")
    targets = parser.parse_args().targets or TARGETS
    if not set(targets) <= set(TARGETS):
        parser.error("unknown target")
    for name in targets:
        baseline, c_units, c_args, _ = audit("c", name)
        candidate, r_units, r_args, measures = audit("rust", name)
        require(baseline["syscfg_sha256"] == candidate["syscfg_sha256"], f"{name}: syscfg differs")
        require(shared_arguments("c", c_units, c_args) == shared_arguments("rust", r_units, r_args),
                f"{name}: common C/ASM or linker arguments differ")
        omitted = set(candidate["rust_expected"]) | set(MODULES["os_msys.c"]["selftest_functions"]) | {POLICY["smoke_marker"]}
        shared = lambda r: {s: o for s, o in r["owners"].items() if s not in omitted}
        require(shared(baseline) == shared(candidate), f"{name}: retained C/ASM providers differ")
        require(baseline["default_event_queue"]["bytes"] == candidate["default_event_queue"]["bytes"]
                == measures["values"]["os_eventq.size"], f"{name}: default event queue ABI")
        require(baseline["memory_app_sha256"] == candidate["memory_app_sha256"], f"{name}: C memory fixture objects differ")
        require(baseline["archive_data"] == candidate["archive_data"], f"{name}: global size/section in producer objects")
        for k in baseline["fixed_stacks"]:
            require(baseline["fixed_stacks"][k]["bytes"] == candidate["fixed_stacks"][k]["bytes"], f"{name}: stack size")
        for k in (".image_header", ".interrupts", ".vector_relocation"):
            require(baseline["linker_sections"].get(k) == candidate["linker_sections"].get(k), f"{name}: {k} placement")
        require(baseline["global_bytes"] == candidate["global_bytes"], f"{name}: final exported global sizes")
        require({s:h for s,h in baseline["arch_object_sha256"].items() if s not in CORE} == candidate["arch_object_sha256"], f"{name}: arch object changed")
        results["c/"+name], results["rust/"+name] = baseline, candidate
        layouts[name] = {k: measures[k] for k in ("target", "values", "syscfg_sha256")}
        print(name, len(candidate["migrated"]), "live Rust kernel exports,", candidate["compiled_units"], "Newt objects")
    if {"ipc-opt","lifecycle-opt","memory-opt"} <= set(targets):
        combined = results["rust/ipc-opt"]["migrated"].keys() | results["rust/lifecycle-opt"]["migrated"].keys()
        combined |= results["rust/memory-opt"]["migrated"].keys()
        require(MIGRATED <= combined, f"Missing final ARM providers: {MIGRATED-combined}")
    if CORE and targets == TARGETS:
        arm = [results["rust/"+t] for t in targets if t != "selftest" and not t.endswith("-native")]
        expected = set().union(*(r["rust_expected"] for r in arm))
        proven = set().union(*(r["migrated"] for r in arm))
        require(expected == proven, f"No final ARM map for: {expected-proven}")
    evidence_dir = REPORTS
    if targets != TARGETS:
        if CORE:
            evidence_dir = REPORTS/"subsets"/("-".join(targets))
        elif STAGE == "msys":
            evidence_dir = REPORTS/"stages/msys"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir/"abi.json").write_text(json.dumps(layouts, indent=2)+"\n")
    (evidence_dir/"ownership.json").write_text(json.dumps(results, indent=2)+"\n")
    print(f"PASS {STAGE}: ELF/map, {len(set().union(*(r['rust_expected'] for r in results.values())))} configured exports, static storage, source exclusion and target ABI")


if __name__ == "__main__":
    main()
