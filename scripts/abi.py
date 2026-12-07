# SPDX-License-Identifier: Apache-2.0
"""Compile a GCC oracle and independently check bindgen types with rustc."""
import hashlib
import json
import re
from pathlib import Path
import struct
import subprocess
from common import ROOT

# Each field has the C spelling and, for anonymous members, bindgen's Rust path.
FIELDS = {
    "os_task": """t_stackptr t_stackbottom t_stacksize t_taskid t_prio t_state t_flags
              t_lockcnt t_pad t_name t_func t_arg t_obj=__bindgen_anon_1.t_obj t_mutex=__bindgen_anon_1.t_mutex t_sem=__bindgen_anon_1.t_sem
              t_sanity_check t_next_wakeup t_run_time t_ctx_sw_cnt
              t_os_task_list.stqe_next t_os_list.tqe_next t_os_list.tqe_prev t_obj_list.sle_next""",
    "os_task_list": "tqh_first tqh_last",
    "os_task_stailq": "stqh_first stqh_last",
    "os_task_obj": "obj_head.slh_first",
    "os_sanity_check": "sc_checkin_last sc_checkin_itvl sc_func sc_arg sc_next.sle_next",
    "os_sem": "sem_head.slh_first _pad sem_tokens",
    "os_mutex": "mu_head.slh_first _pad mu_prio mu_level mu_owner",
    "os_event": "ev_queued ev_cb ev_arg ev_next.stqe_next",
    "os_eventq": "evq_owner evq_task evq_list.stqh_first evq_list.stqh_last",
    "os_callout": "c_ev c_evq c_ticks c_next.tqe_next c_next.tqe_prev",
    "os_callout_list": "tqh_first tqh_last",
    "os_mempool": """mp_block_size mp_num_blocks mp_num_free mp_min_free mp_flags mp_membuf_addr
                   mp_list.stqe_next slh_first=__bindgen_anon_1.slh_first name""",
    "os_mempool_info": "omi_block_size omi_num_blocks omi_num_free omi_min_free omi_name",
    "os_mempool_list": "stqh_first stqh_last",
    "os_mbuf_list": "stqh_first stqh_last",
    "os_mempool_ext": "mpe_mp mpe_put_cb mpe_put_arg",
    "os_memblock": "mb_next.sle_next",
    "os_mbuf": "om_data om_flags om_pkthdr_len om_len om_omp om_next.sle_next om_databuf",
    "os_mbuf_pkthdr": "omp_len omp_flags omp_next.stqe_next",
    "os_mbuf_pool": "omp_databuf_len omp_pool omp_next.stqe_next",
    "os_mqueue": "mq_head.stqh_first mq_head.stqh_last mq_ev",
    "os_task_info": "oti_prio oti_taskid oti_state oti_stkusage oti_stksize oti_cswcnt oti_runtime oti_last_checkin oti_next_checkin oti_name",
    "os_time_change_info": "tci_prev_tv tci_prev_tz tci_cur_tv tci_cur_tz tci_newly_synced",
    "os_time_change_listener": "tcl_fn tcl_arg tcl_next.stqe_next",
    "os_timeval": "tv_sec tv_usec",
    "os_timezone": "tz_minuteswest tz_dsttime",
}
SCALARS = ("os_time_t", "os_stime_t", "os_error_t", "os_stack_t", "os_sr_t", "os_mempool_put_fn",
           "os_task_func_t", "os_event_fn", "os_time_change_fn", "os_membuf_t", "os_task_state_t")


def expressions(fields=FIELDS):
    for name in (*fields, *SCALARS):
        ctype = ("struct " if name in fields else "") + name
        if name in ("os_event_fn", "os_time_change_fn", "os_mempool_put_fn"):
            ctype += " *"  # C names the function type; bindgen represents the nullable pointer.
        yield name+".size", f"sizeof({ctype})", f"size_of::<{name}>()"
        yield name+".align", f"_Alignof({ctype})", f"align_of::<{name}>()"
        for paths in fields.get(name, "").split():
            c, _, rust = paths.partition("=")
            yield name+"."+c, f"offsetof({ctype}, {c})", f"offset_of!({name}, {rust or c})"
    for key, c, rust in [("ticks", "OS_TICKS_PER_SEC", "RUST_MYNEWT_TICKS"),
                         ("stack_alignment", "OS_STACK_ALIGNMENT", "RUST_MYNEWT_STACK_ALIGN"),
                         ("timeout_never", "OS_TIMEOUT_NEVER", "RUST_MYNEWT_TIMEOUT_NEVER"),
                         ("no_timeout", "OS_TASK_FLAG_NO_TIMEOUT", "RUST_MYNEWT_NO_TIMEOUT"),
                         ("stack_check", "MYNEWT_VAL(OS_CTX_SW_STACK_CHECK)", "RUST_MYNEWT_STACK_CHECK"),
                         ("stack_guard", "MYNEWT_VAL(OS_CTX_SW_STACK_GUARD)", "RUST_MYNEWT_STACK_GUARD"),
                         ("stack_pattern", "OS_STACK_PATTERN", "RUST_MYNEWT_STACK_PATTERN"),
                         ("task_runtime_cputime", "MYNEWT_VAL(OS_TASK_RUN_TIME_CPUTIME)", "RUST_MYNEWT_CPUTIME"),
                         ("sysview", "MYNEWT_VAL(OS_SYSVIEW)", "RUST_MYNEWT_SYSVIEW")]:
        yield key, c, f"{rust} as usize"
    for name, value in (("wait_flags", "RUST_MYNEWT_WAIT_FLAGS"), ("scheduling", "RUST_MYNEWT_SCHEDULING"),
                        ("time_debug", "RUST_MYNEWT_TIME_DEBUG"), ("enoent", "RUST_MYNEWT_ENOENT"),
                        ("callout_trace", "RUST_MYNEWT_CALLOUT_TRACE"), ("task_name_len", "OS_TASK_MAX_NAME_LEN")):
        rust = "RUST_MYNEWT_TASK_NAME_LEN" if name == "task_name_len" else value
        yield name, value, f"{rust} as u32 as usize"
    for name in ("sem_trace", "mutex_trace", "eventq_trace", "eventq_debug", "eventq_monitor",
                 "sem_wait", "mutex_wait", "evq_wait", "alignment", "pool_ext", "pool_check", "pool_guard", "pool_poison",
                 "mempool_trace", "mbuf_trace", "test_pool_list", "msys_1_enabled", "msys_2_enabled",
                 "msys_1_count", "msys_2_count", "msys_1_size", "msys_2_size", "msys_1_words",
                 "msys_2_words", "msys_1_min", "msys_2_min", "msys_sanity", "msys_interval"):
        value = "RUST_MYNEWT_" + name.upper()
        yield name, value, f"{value} as usize"
    # The byte/word macros include an extra guard only for ordinary pools.
    for size in (1, 37, 68, 255):
        mask = "(RUST_MYNEWT_ALIGNMENT as usize - 1)"
        rounded = f"(({size}usize + {mask}) & !{mask})"
        stride = f"({rounded} + if RUST_MYNEWT_POOL_GUARD != 0 {{ size_of::<os_membuf_t>() }} else {{ 0 }})"
        yield f"pool.sample_{size}.bytes", f"OS_MEMPOOL_BYTES(3,{size})", f"3 * {stride}"
        yield f"pool.sample_{size}.words", f"OS_MEMPOOL_SIZE(3,{size})", f"3 * {stride} / size_of::<os_membuf_t>()"
    yield "pool.name_len", "OS_MEMPOOL_INFO_NAME_LEN", "RUST_MYNEWT_POOL_NAME as usize"
    yield "task.wait_union.size", "sizeof(((struct os_task *)0)->t_obj)", "size_of::<os_task__bindgen_ty_1>()"
    yield "task.wait_union.align", "_Alignof(void *)", "align_of::<os_task__bindgen_ty_1>()"
    yield "queue_trace", "RUST_MYNEWT_QUEUE_TRACE", "RUST_MYNEWT_QUEUE_TRACE as usize"


def write_changed(path, data):
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def generate(work, target_dir, output, core=False):
    output.mkdir(parents=True, exist_ok=True)
    # Newt's per-object command survives an incremental build and preserves argv.
    recipe = "app/integration/marker/**/core_platform.o.cmd" if core else "app/@apache-mynewt-core/kernel/os/**/os.o.cmd"
    cmdfile, = target_dir.glob(recipe)
    args = cmdfile.read_text().splitlines()
    cc = args[0]
    flags = args[1:args.index("-MMD")]
    def run(*cmd, **kwargs):
        return subprocess.check_output(cmd, cwd=work, **kwargs)
    header = ROOT / "abi/probe.h"
    fields = dict(FIELDS)
    if core:
        src = work/"repos/apache-mynewt-core/kernel/os/src"
        flags += ["-DRUST_MYNEWT_M6=1", "-I"+str(src), "-I"+str(output)]
        fields.update(os_dev="od_handlers od_init od_init_arg od_stage od_priority od_open_ref od_flags od_name od_next.stqe_next",
                      os_dev_handlers="od_open od_suspend od_resume od_close", rm_sanity_head="slh_first",
                      rm_device_head="stqh_first stqh_last",
                      hal_timer="bsp_timer cb_func cb_arg expiry link.tqe_next link.tqe_prev",
                      hal_bsp_mem_dump="hbmd_start hbmd_size")
        if "-mcpu=cortex-m4" in flags:
            # Only types are taken from the private pinned translation units. Neither C
            # implementation is compiled or linked. Both GCC and bindgen see these types.
            decls = []
            for filename, names in (("os_arch_arm.c", ("stack_frame",)),
                                    ("os_fault.c", ("trap_frame", "exception_frame"))):
                src_text = (src/"arch/cortex_m4"/filename).read_text()
                for name in names:
                    decl, = re.findall(r"^struct "+name+r" \{.*?^\};", src_text, re.M|re.S)
                    decls.append(decl)
            write_changed(output/"m6-private.h", ("\n".join(decls)+"\n").encode())
            fields.update(stack_frame="r4 r5 r6 r7 r8 r9 r10 r11 r0 r1 r2 r3 r12 lr pc xpsr",
                          trap_frame="ef r4 r5 r6 r7 r8 r9 r10 r11 lr", exception_frame="r0 r1 r2 r3 r12 lr pc psr")
    entries = list(expressions(fields))
    if core:
        for option in ("idle_words","main_words","idle_min","idle_max","sanity_ticks","watchdog","timer","stacktrace",
                       "cputime_hz","cputime_rtc"):
            value = "RUST_MYNEWT_"+option.upper()
            entries.append((option, value, value+" as usize"))
    defines = run(cc, *flags, "-dM", "-E", "-x", "c", header, text=True)
    def offsets(name, fields):
        for field in fields.split():
            entries.append((name+"."+field, f"offsetof(struct {name}, {field})", f"offset_of!({name}, {field})"))
    if "#define MYNEWT_PROBE_EVENTQ_DEBUG_FIELDS 1" in defines:
        offsets("os_eventq", "evq_prev")
    if "#define MYNEWT_PROBE_EVENTQ_MONITOR_FIELDS 1" in defines:
        offsets("os_eventq", "evq_mon evq_mon_elems")
        entries += [("os_eventq_mon.size", "sizeof(struct os_eventq_mon)", "size_of::<os_eventq_mon>()"),
                    ("os_eventq_mon.align", "_Alignof(struct os_eventq_mon)", "align_of::<os_eventq_mon>()")]
        offsets("os_eventq_mon", "em_ev em_cb em_cnt em_min em_max em_cum")
    if re.search(r"^#define QUEUE_MACRO_DEBUG_TRACE\b", defines, re.M):
        entries.extend([("queue_metadata.size", "sizeof(struct qm_trace)", "size_of::<qm_trace>()"),
                        ("queue_metadata.align", "_Alignof(struct qm_trace)", "align_of::<qm_trace>()"),
                        ("queue_head.trace", "offsetof(struct os_task_list, trace)", "offset_of!(os_task_list, trace)"),
                        ("task.link.trace", "offsetof(struct os_task, t_os_list.trace)", "offset_of!(os_task, t_os_list.trace)")])
        for name, field in (("os_callout_list", "trace"), ("os_callout", "c_next.trace")):
            entries.append((name+"."+field, f"offsetof(struct {name}, {field})", f"offset_of!({name}, {field})"))
        for field in ("prevline", "lastline", "prevfile", "lastfile"):
            entries.append(("queue_metadata."+field, f"offsetof(struct qm_trace, {field})", f"offset_of!(qm_trace, {field})"))
    values = ",\n".join(c for _, c, _ in entries)
    source = f'#include "{header}"\n__attribute__((section(".mynewt_abi"), used))\nconst uint32_t values[] = {{\n{values}\n}};\n'
    oracle = output / "gcc-layout.o"
    run(cc, *flags, "-x", "c", "-c", "-", "-o", oracle, input=source.encode())
    prefix = cc[:-3] if cc.endswith("gcc") else ""
    binary = output / "gcc-layout.bin"
    run(prefix+"objcopy", "-j", ".mynewt_abi", "-O", "binary", oracle, binary)
    numbers = struct.unpack(f"<{len(entries)}I", binary.read_bytes())
    measured = dict(zip((key for key, _, _ in entries), numbers))
    attrs = run(prefix+"readelf", "-hA", cmdfile.with_suffix(""), text=True)
    if "little endian" not in attrs:
        raise ValueError("Unsupported target byte order")
    if re.search(r"Machine:\s+ARM\b", attrs):
        hard = "Tag_ABI_VFP_args: VFP registers" in attrs
        if "Tag_CPU_arch: v7E-M" not in attrs or "-mcpu=cortex-m4" not in flags:
            raise ValueError("Unsupported ARM architecture")
        triple = "thumbv7em-none-eabihf" if hard else "thumbv7em-none-eabi"
        clang_flags = ["--target=arm-none-eabi", "-mcpu=cortex-m4", "-mthumb"]
        if hard:
            clang_flags.extend(["-mfloat-abi=hard", "-mfpu=fpv4-sp-d16"])
    elif "Advanced Micro Devices X86-64" in attrs:
        triple = "x86_64-unknown-linux-gnu"
        clang_flags = ["--target=x86_64-linux-gnu"]
    else:
        raise ValueError("Unsupported C ABI: " + attrs)
    if measured["os_error_t.size"] == 1:
        clang_flags.append("-fshort-enums")
    # GCC expands its ARM system headers and CMSIS with the kernel's exact argv.
    # On Linux, glibc selects compiler-specific fortified inlines. Let Clang
    # preprocess the same headers and flags using its own builtin declarations.
    if triple.startswith("thumb"):
        bind_header = output / "probe.i"
        with bind_header.open("wb") as stream:
            subprocess.run([cc, *flags, "-E", "-P", "-x", "c", header], cwd=work,
                           stdout=stream, check=True)
    else:
        bind_header = header
        clang_flags.extend(flags)
    binding = run("bindgen", bind_header, "--use-core", "--no-doc-comments", "--no-layout-tests",
                  "--no-derive-debug", "--no-derive-copy", "--formatter=prettyplease", "--wrap-unsafe-ops",
                  "--allowlist-type", "("+"|".join((*fields, *SCALARS))+")",
                  "--rust-target", "1.85", "--rust-edition", "2024",
                  "--allowlist-function", "SEGGER_SYSVIEW_Record(Void|U32|U32x2|U32x3|EndCall|EndCallU32)|rust_mynewt_.*|os_sched.*|os_arch_(save_sr|restore_sr|ctx_sw|task_stack_init)|os_task_.*|os_sanity_check_(init|register)|os_started|os_time_.*|os_(settimeofday|gettimeofday|get_uptime.*)|os_callout_.*|os_(sem|mutex|eventq)_.*|os_cputime_.*|os_(mempool|memblock|mbuf|msys|mqueue)_.*|get_msys_pool_list|mem_init_mbuf_pool|os_(init.*|idle_task|pkg_init|start|reboot|system_reset|sanity_.*|dev_.*|error_to_sys|malloc|free|realloc|arch_.*|set_env|default_irq.*|stacktrace|tick_.*)|get_(le|be).*|put_(le|be).*|swap_.*|hal_(timer_.*|bsp_.*|watchdog_.*|system_reset)|sysdown|malloc|realloc|free|__assert_func|timer_handler|(SVC|PendSV|SysTick)_Handler|memcmp|strcmp",
                  "--allowlist-var", "RUST_MYNEWT_.*|OS_DEV_.*|os_flags|g_idle_task|g_os_(main_task|idle_ctr|sanity_check_.*)|g_os_started|g_os_time|g_os_task_list|g_task_id|g_callout_list|g_os_mempool_list", "--", "-x", "c", "-std=c11", *clang_flags)
    write_changed(output / "bindings.rs", binding)
    checks = ["use core::mem::{size_of, align_of, offset_of};", "const _: () = {"]
    for (_, _, expression), value in zip(entries, numbers):
        checks.append(f"    assert!({expression} == {value});")
    checks.append("};\n")
    write_changed(output / "layout.rs", "\n".join(checks).encode())
    report = {"target": triple, "gcc": cc, "flags": flags, "object": str(cmdfile.with_suffix("")),
              "syscfg_sha256": hashlib.sha256((target_dir/"generated/include/syscfg/syscfg.h").read_bytes()).hexdigest(),
              "values": measured, "gcc_object_elf_attributes": attrs}
    (output / "abi.json").write_text(json.dumps(report, indent=2)+"\n")
    return triple
