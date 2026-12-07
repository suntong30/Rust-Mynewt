// SPDX-License-Identifier: Apache-2.0
//! PCA10056 ARMv7E-M software exception frames. The original exception entry,
//! hardware stacking, R4-R11 save/restore and exception return remain in HAL_CM4.s.
use crate::ffi as c;
use c::{os_error_t, os_sr_t, os_stack_t, os_task};
use core::{
    arch::{asm, global_asm},
    ffi::{c_char, c_int},
    mem::offset_of,
};
signature!(os_arch_ctx_sw, (*mut os_task) -> ());
signature!(os_arch_save_sr, () -> os_sr_t);
signature!(os_arch_restore_sr, (os_sr_t) -> ());
signature!(os_arch_in_critical, () -> c_int);
signature!(os_arch_task_stack_init, (*mut os_task,*mut os_stack_t,c_int) -> *mut os_stack_t);
signature!(os_arch_os_init, () -> os_error_t);
signature!(os_arch_init, () -> ());
signature!(os_arch_start, () -> u32);
signature!(timer_handler, () -> ());
signature!(os_default_irq, (*mut c::trap_frame) -> ());
const _: unsafe extern "C" fn() -> os_error_t = c::os_arch_os_start;
const _: unsafe extern "C" fn(*const c_char, c_int, *const c_char, *const c_char) -> ! =
    c::__assert_func;
const _: () = assert!(
    offset_of!(c::os_task, t_stackptr) == 0
        && size_of::<os_stack_t>() == 4
        && size_of::<c::stack_frame>() == 64
        && offset_of!(c::stack_frame, r0) == 32
        && offset_of!(c::exception_frame, pc) == 24
        && size_of::<c::trap_frame>() == 40
);
const LOWEST: u32 = (1 << c::RUST_MYNEWT_IRQ_BITS) - 1;
#[unsafe(no_mangle)]
pub static mut os_flags: u32 = c::RUST_MYNEWT_RUN_PRIV as u32;

// SAFETY: os_set_env switches SP from MSP to PSP. No Rust frame or spill can
// span that instruction. The idle scratch PSP is one word below an aligned frame.
// Align for the Rust AAPCS call, then restore the original scratch SP for SVC.
// os_set_env leaves R1 (incoming LR) untouched.
// The assert veneer captures the call site's LR before any Rust prologue.
global_asm!(r#"
    .syntax unified
    .thumb
    .section .text.os_arch_os_start,"ax",%progbits
    .global os_arch_os_start
    .type os_arch_os_start,%function
    .thumb_func
os_arch_os_start:
    mov r1, lr
    ldr r0, =g_idle_task
    ldr r0, [r0]
    subs r0, #4
    bl os_set_env
    mov r3, sp
    bic r2, r3, #7
    mov sp, r2
    push {{r1, r3}}
    bl {check}
    pop {{r1, r3}}
    mov sp, r3
    cmp r0, #{ok}
    bne 1f
    mov lr, r1
    ldr r12, =os_arch_start
    svc 0
    movs r0, #{ok}
    bx lr
1:  bx r1
    .size os_arch_os_start, .-os_arch_os_start
    .ltorg
    .section .text.__assert_func,"ax",%progbits
    .global __assert_func
    .type __assert_func,%function
    .thumb_func
__assert_func:
    mov r2, lr
    b {assert}
    .size __assert_func, .-__assert_func
"#, check = sym start_checked, ok = const c::os_error_OS_OK, assert = sym assert_failed);

fn ipsr() -> u32 {
    let value;
    // SAFETY: Read-only ARM exception number, no memory or stack access.
    unsafe {
        asm!("mrs {}, IPSR", out(reg) value, options(nomem,nostack,preserves_flags));
    }
    value
}
fn control() -> u32 {
    let value;
    // SAFETY: Read-only thread privilege and stack-selection state.
    unsafe {
        asm!("mrs {}, CONTROL", out(reg) value, options(nomem,nostack,preserves_flags));
    }
    value
}
unsafe fn svc(entry: usize) {
    // SAFETY: SVC #0 dispatches the Thumb function address in R12 on the MSP.
    // Model all C caller-saved registers and memory; no borrow crosses this call.
    unsafe {
        asm!("svc 0", inlateout("r12") entry => _, clobber_abi("C"));
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_save_sr() -> os_sr_t {
    let old: u32;
    // SAFETY: Privileged single-core kernel. asm memory clobbers fence the
    // protected C/Rust accesses. Nested BASEPRI restores the previous threshold.
    unsafe {
        if c::RUST_MYNEWT_BASEPRI != 0 {
            asm!("mrs {old}, BASEPRI", "msr BASEPRI, {mask}", old=out(reg) old, mask=in(reg) c::RUST_MYNEWT_BASEPRI as u32, options(nostack,preserves_flags));
            old
        } else {
            asm!("mrs {}, PRIMASK", "cpsid i", out(reg) old, options(nostack,preserves_flags));
            old & 1
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_restore_sr(saved: os_sr_t) {
    // SAFETY: Caller supplies its matching saved status, restoring caller-held masks.
    unsafe {
        if c::RUST_MYNEWT_BASEPRI != 0 {
            asm!("msr BASEPRI, {}", in(reg) saved, options(nostack,preserves_flags));
        } else if saved == 0 {
            asm!("cpsie i", options(nostack, preserves_flags));
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_in_critical() -> c_int {
    let mask: u32;
    // SAFETY: Read the configured interrupt mask without modifying it.
    unsafe {
        if c::RUST_MYNEWT_BASEPRI != 0 {
            asm!("mrs {}, BASEPRI", out(reg) mask, options(nostack,preserves_flags));
            (mask != 0) as c_int
        } else {
            asm!("mrs {}, PRIMASK", out(reg) mask, options(nostack,preserves_flags));
            (mask & 1) as c_int
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn timer_handler() {
    // SAFETY: Called by the original SysTick assembly on the exception stack.
    unsafe {
        c::os_time_advance(1);
    }
}
#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_ctx_sw(next: *mut os_task) {
    // SAFETY: The scheduler supplies the live next TCB and owns queue/mask state.
    unsafe {
        c::os_sched_ctx_sw_hook(next);
        c::rust_mynewt_pend_switch();
    }
}
extern "C" fn task_returned() -> ! {
    // Upstream has no return trampoline for a completed task.
    loop {
        core::hint::spin_loop();
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_task_stack_init(
    t: *mut os_task,
    top: *mut os_stack_t,
    _: c_int,
) -> *mut os_stack_t {
    // SAFETY: Caller supplies an aligned fixed stack with room for the software
    // and basic exception frames and a live TCB. The original assembly captures R4-R11.
    unsafe {
        let frame = top.cast::<c::stack_frame>().sub(1);
        (*frame).r1 = 0;
        (*frame).r2 = 0;
        (*frame).r3 = 0;
        (*frame).r12 = 0;
        c::os_arch_init_task_stack(frame.cast());
        (*frame).xpsr = 0x0100_0000;
        (*frame).pc = (*t).t_func.map_or(0, |f| f as u32);
        (*frame).r0 = (*t).t_arg as u32;
        (*frame).lr = task_returned as u32;
        frame.cast()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_init() {
    // SAFETY: Runs privileged, directly at boot or via the SVC dispatcher.
    unsafe {
        c::rust_mynewt_trap_divzero();
        c::os_init_idle_task();
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_os_init() -> os_error_t {
    if ipsr() != 0 {
        return c::os_error_OS_ERR_IN_ISR;
    }
    // SAFETY: Startup owns the relocated vector table and CMSIS priority bytes.
    // The interrupt ranges and signed exception numbers come from this board's headers.
    unsafe {
        for i in 0..c::RUST_MYNEWT_PRIORITY_BYTES as u32 {
            c::rust_mynewt_drop_irq_priority(i);
        }
        let offset = c::RUST_MYNEWT_USER_IRQ as c_int;
        for irq in (2 - offset)..(c::RUST_MYNEWT_VECTORS as c_int - offset) {
            c::rust_mynewt_set_vector(irq, c::os_default_irq_asm as u32);
        }
        c::rust_mynewt_set_vector(c::RUST_MYNEWT_SVC as c_int, c::SVC_Handler as u32);
        c::rust_mynewt_set_vector(c::RUST_MYNEWT_PENDSV as c_int, c::PendSV_Handler as u32);
        c::rust_mynewt_set_vector(c::RUST_MYNEWT_SYSTICK as c_int, c::SysTick_Handler as u32);
        c::rust_mynewt_set_priority(c::RUST_MYNEWT_PENDSV as c_int, LOWEST);
        c::rust_mynewt_set_priority(c::RUST_MYNEWT_SVC as c_int, 1);
        if control() & 1 == 0 {
            os_arch_init();
        } else {
            svc(os_arch_init as usize);
        }
    }
    c::os_error_OS_OK
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_arch_start() -> u32 {
    // SAFETY: SVC executes on MSP; PSP points to the selected task's hardware
    // frame before exception return. Publish g_os_started only after tick_init.
    unsafe {
        let t = c::os_sched_next_task();
        c::os_sched_set_current_task(t);
        let psp = (*t).t_stackptr.byte_add(offset_of!(c::stack_frame, r0));
        asm!("msr PSP, {}", in(reg) psp, options(nostack,preserves_flags));
        c::os_tick_init(c::RUST_MYNEWT_TICKS as u32, (LOWEST - 1) as c_int);
        c::g_os_started = 1;
        os_arch_ctx_sw(t);
        (*t).t_arg as u32
    }
}
unsafe extern "C" fn start_checked() -> os_error_t {
    if ipsr() != 0 {
        return c::os_error_OS_ERR_IN_ISR;
    }
    let mode = control() & 3;
    // SAFETY: The veneer aligns SP for this call and restores the exact upstream
    // scratch SP before SVC. Only the volatile boot policy is consulted here.
    unsafe {
        if mode & 2 == 0 || mode & 1 != (os_flags & 1) {
            return c::os_error_OS_ERR_PRIV;
        }
    }
    c::os_error_OS_OK
}

unsafe extern "C" fn assert_failed(file: *const c_char, line: c_int, lr: u32) -> ! {
    // SAFETY: Assertion terminates in NMI/reset. The veneer supplied the caller PC;
    // a non-null file is a C string. Preserve the unbalanced fatal interrupt mask.
    unsafe {
        os_arch_save_sr();
        c::rust_mynewt_console_blocking();
        if file.is_null() {
            c::rust_mynewt_printf(c"Assert @ 0x%x\n".as_ptr(), lr);
        } else {
            c::rust_mynewt_printf(c"Assert @ 0x%x - %s:%d\n".as_ptr(), lr, file, line);
        }
        c::rust_mynewt_pend_nmi();
        c::hal_system_reset()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_default_irq(tf: *mut c::trap_frame) {
    // SAFETY: HAL_CM4.s pushes R3-R11,LR and selects MSP/PSP as tf->ef. Both
    // frames remain live until reset. C varargs use ARM 32-bit unsigned long values.
    unsafe {
        let ef = (*tf).ef;
        c::rust_mynewt_console_blocking();
        c::rust_mynewt_printf(
            c"Unhandled interrupt (%ld), exception sp 0x%08lx\n".as_ptr(),
            c::rust_mynewt_fault_icsr() & c::RUST_MYNEWT_ACTIVE_MASK as u32,
            ef as u32,
        );
        c::rust_mynewt_printf(
            c" r0:0x%08lx  r1:0x%08lx  r2:0x%08lx  r3:0x%08lx\n".as_ptr(),
            (*ef).r0,
            (*ef).r1,
            (*ef).r2,
            (*ef).r3,
        );
        c::rust_mynewt_printf(
            c" r4:0x%08lx  r5:0x%08lx  r6:0x%08lx  r7:0x%08lx\n".as_ptr(),
            (*tf).r4,
            (*tf).r5,
            (*tf).r6,
            (*tf).r7,
        );
        c::rust_mynewt_printf(
            c" r8:0x%08lx  r9:0x%08lx r10:0x%08lx r11:0x%08lx\n".as_ptr(),
            (*tf).r8,
            (*tf).r9,
            (*tf).r10,
            (*tf).r11,
        );
        c::rust_mynewt_printf(
            c"r12:0x%08lx  lr:0x%08lx  pc:0x%08lx psr:0x%08lx\n".as_ptr(),
            (*ef).r12,
            (*ef).lr,
            (*ef).pc,
            (*ef).psr,
        );
        c::rust_mynewt_printf(
            c"ICSR:0x%08lx HFSR:0x%08lx CFSR:0x%08lx\n".as_ptr(),
            c::rust_mynewt_fault_icsr(),
            c::rust_mynewt_fault_hfsr(),
            c::rust_mynewt_fault_cfsr(),
        );
        c::rust_mynewt_printf(
            c"BFAR:0x%08lx MMFAR:0x%08lx\n".as_ptr(),
            c::rust_mynewt_fault_bfar(),
            c::rust_mynewt_fault_mmfar(),
        );
        #[cfg(mynewt_stacktrace)]
        c::os_stacktrace(ef.add(1) as usize);
        c::hal_system_reset();
    }
}
