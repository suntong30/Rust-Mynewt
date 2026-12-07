// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt boot ordering, fixed idle/main storage, watchdog and tickless idle.
use crate::{ffi as c, tick_delta};
use core::ffi::{c_char, c_int, c_void};
use core::{mem::zeroed, ptr::null_mut};
type Main = Option<unsafe extern "C" fn(c_int, *mut *mut c_char) -> c_int>;

signature!(os_init, (Main) -> ());
signature!(os_init_idle_task, () -> ());
signature!(os_idle_task, (*mut c_void) -> ());
signature!(os_started, () -> c_int);
signature!(os_start, () -> ());
signature!(os_pkg_init, () -> ());
signature!(os_reboot, (c_int) -> ());
signature!(os_system_reset, () -> ());

// SAFETY: The generated TCB consists of integers, nullable pointers and C callbacks;
// the BSS initial state, fixed addresses and alignment agree with the C definitions.
#[unsafe(no_mangle)]
pub static mut g_idle_task: c::os_task = unsafe { zeroed() };
#[unsafe(no_mangle)]
pub static mut g_os_main_task: c::os_task = unsafe { zeroed() };
#[unsafe(no_mangle)]
pub static mut g_os_started: c_int = 0;
#[unsafe(no_mangle)]
pub static mut g_os_idle_ctr: u32 = 0;
#[cfg_attr(target_arch = "arm", repr(C, align(8)))]
#[cfg_attr(target_arch = "x86_64", repr(C, align(16)))]
struct Stack<const N: usize>([c::os_stack_t; N]);
const IDLE: usize = c::RUST_MYNEWT_IDLE_WORDS as usize;
const MAIN: usize = c::RUST_MYNEWT_MAIN_WORDS as usize;
const _: () = assert!(
    core::mem::align_of::<Stack<1>>() == c::RUST_MYNEWT_STACK_ALIGN as usize
        && IDLE <= u16::MAX as usize
        && MAIN <= u16::MAX as usize
);
static mut IDLE_STACK: Stack<IDLE> = Stack([0; IDLE]);
static mut MAIN_STACK: Stack<MAIN> = Stack([0; MAIN]);

pub(crate) fn check(ok: bool) {
    if c::RUST_MYNEWT_ASSERTIONS != 0 && !ok {
        // SAFETY: Non-returning C assertion in assertion-enabled configurations.
        unsafe { c::rust_mynewt_kernel_assert_failed() };
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_started() -> c_int {
    // SAFETY: Single-core OS startup publishes this flag before the first dispatch.
    unsafe { g_os_started }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_idle_task(_: *mut c_void) {
    // SAFETY: Only the unique idle task enters. The two queues, reading the
    // clock, and entering HAL sleep share the exact saved interrupt mask.
    unsafe {
        let interval = c::RUST_MYNEWT_SANITY_TICKS as u32;
        let mut last = 0u32;
        if c::RUST_MYNEWT_WATCHDOG != 0 {
            c::hal_watchdog_tickle();
        }
        loop {
            let ctr = &raw mut g_os_idle_ctr;
            ctr.write_volatile(ctr.read_volatile().wrapping_add(1));
            let now = c::os_time_get();
            if tick_delta(now, last.wrapping_add(interval)) >= 0 {
                c::os_sanity_run();
                if c::RUST_MYNEWT_WATCHDOG != 0 {
                    c::hal_watchdog_tickle();
                }
                last = now;
            }
            let sr = c::os_arch_save_sr();
            let now = c::os_time_get();
            let sleep = c::os_sched_wakeup_ticks(now).min(c::os_callout_wakeup_ticks(now));
            let mut sanity = last.wrapping_add(interval).wrapping_sub(now);
            if sanity as i32 <= 0 {
                sanity = sanity.wrapping_add(interval);
            }
            let idle = sleep.min(sanity);
            let idle = if idle < c::RUST_MYNEWT_IDLE_MIN as u32 {
                0
            } else {
                idle.min(c::RUST_MYNEWT_IDLE_MAX as u32)
            };
            c::rust_mynewt_idle_trace();
            c::os_tick_idle(idle);
            c::os_arch_restore_sr(sr);
        }
    }
}
unsafe extern "C" fn main_task(arg: *mut c_void) {
    // SAFETY: os_init passes the non-null C main pointer through its loader ABI.
    // No Rust frame owns any data reachable by the application or event loop.
    unsafe {
        if c::RUST_MYNEWT_TEST_POOL_LIST != 0 {
            c::os_eventq_loop(c::os_eventq_dflt_get());
        } else {
            let main: unsafe extern "C" fn(c_int, *mut *mut c_char) -> c_int =
                core::mem::transmute(arg);
            main(0, null_mut());
        }
        check(false);
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_init_idle_task() {
    // SAFETY: Boot owns the permanent TCB and fixed stack until registration.
    unsafe {
        check(
            c::os_task_init(
                &raw mut g_idle_task,
                c"idle".as_ptr(),
                Some(os_idle_task),
                null_mut(),
                c::RUST_MYNEWT_IDLE_PRIO as u8,
                u32::MAX,
                (&raw mut IDLE_STACK.0).cast(),
                IDLE as u16,
            ) == 0,
        );
        check(c::os_sanity_init() == 0);
        if c::RUST_MYNEWT_WATCHDOG != 0 {
            check(c::hal_watchdog_init(c::RUST_MYNEWT_WATCHDOG as u32) == 0);
        }
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_init(main: Main) {
    // SAFETY: Pre-scheduler boot (or the simulator's quiescent restart). Initialize
    // both heads in their final location before exposing them to HAL and device callbacks.
    unsafe {
        c::rust_mynewt_rtt_init();
        let callouts = &raw mut c::g_callout_list;
        (*callouts).tqh_first = null_mut();
        (*callouts).tqh_last = &raw mut (*callouts).tqh_first;
        #[cfg(mynewt_queue_trace)]
        crate::tailq::record_trace(
            &raw mut (*callouts).trace,
            concat!(file!(), "\0").as_ptr().cast(),
            line!(),
        );
        let tasks = &raw mut c::g_os_task_list;
        (*tasks).stqh_first = null_mut();
        (*tasks).stqh_last = &raw mut (*tasks).stqh_first;
        c::os_eventq_init(c::os_eventq_dflt_get());
        c::os_dev_reset();
        check(c::rust_mynewt_arch_boot() == c::os_error_OS_OK);
        if let Some(main) = main {
            let interval = ((c::RUST_MYNEWT_MAIN_MS as u64 * c::RUST_MYNEWT_TICKS as u64 / 1000)
                as u32)
                .wrapping_mul(2);
            check(
                c::os_task_init(
                    &raw mut g_os_main_task,
                    c"main".as_ptr(),
                    Some(main_task),
                    main as *mut c_void,
                    c::RUST_MYNEWT_MAIN_PRIO as u8,
                    if interval == 0 { u32::MAX } else { interval },
                    (&raw mut MAIN_STACK.0).cast(),
                    MAIN as u16,
                ) == 0,
            );
        }
        c::hal_bsp_init();
        check(
            c::os_dev_initialize_all(c::RUST_MYNEWT_OS_DEV_INIT_PRIMARY as u8) as c::os_error_t
                == c::os_error_OS_OK,
        );
        check(
            c::os_dev_initialize_all(c::RUST_MYNEWT_OS_DEV_INIT_SECONDARY as u8) as c::os_error_t
                == c::os_error_OS_OK,
        );
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_start() {
    // SAFETY: Startup calls this after os_init; the arch routine takes over the stack.
    unsafe {
        if c::RUST_MYNEWT_SCHEDULING != 0 {
            if c::RUST_MYNEWT_WATCHDOG != 0 {
                c::hal_watchdog_enable();
            }
            check(c::os_arch_os_start() == c::os_error_OS_OK);
        } else {
            check(false);
        }
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_pkg_init() {
    // SAFETY: SYSINIT checks its own active phase. Device handlers may reenter the registry.
    unsafe {
        c::rust_mynewt_sysinit_active();
        check(
            c::os_dev_initialize_all(c::RUST_MYNEWT_OS_DEV_INIT_KERNEL as u8) as c::os_error_t
                == c::os_error_OS_OK,
        );
        c::os_mempool_module_init();
        c::os_msys_init();
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_reboot(reason: c_int) {
    // SAFETY: Same platform shutdown callback chain and reason as the C API.
    unsafe {
        c::sysdown(reason);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_system_reset() {
    // SAFETY: Reset is a platform non-returning operation.
    unsafe {
        if c::RUST_MYNEWT_WATCHDOG != 0 {
            c::hal_watchdog_tickle();
        }
        c::hal_system_reset();
    }
}
