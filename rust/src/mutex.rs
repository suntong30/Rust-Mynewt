// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt recursive mutexes with direct ownership transfer.
use crate::{ffi as c, wait};
use c::{os_error_t, os_mutex, os_time_t};
use core::ptr::{null_mut, read_volatile};

signature!(os_mutex_init, (*mut os_mutex) -> os_error_t);
signature!(os_mutex_pend, (*mut os_mutex, os_time_t) -> os_error_t);
signature!(os_mutex_release, (*mut os_mutex) -> os_error_t);
const WAIT: u8 = c::RUST_MYNEWT_MUTEX_WAIT as u8;

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mutex_init(mu: *mut os_mutex) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_OK;
    }
    // SAFETY: Non-null denotes fresh writable storage. Leave the C padding untouched.
    unsafe {
        let ret = if mu.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            #[cfg(mynewt_mutex_trace)]
            c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_MUTEX_INIT as _, mu as u32);
            (*mu).mu_level = 0;
            (*mu).mu_prio = 0;
            (*mu).mu_owner = null_mut();
            (*mu).mu_head.slh_first = null_mut();
            c::os_error_OS_OK
        };
        #[cfg(mynewt_mutex_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MUTEX_INIT as _, ret as u32);
        ret
    }
}

unsafe fn acquire(mu: *mut os_mutex, timeout: os_time_t) -> os_error_t {
    // SAFETY: Called in a started task with a live C mutex. The saved mask protects
    // ownership, the inherited priority and both intrusive lists. A sleeping frame
    // retains raw addresses only. The wakeup path detaches its wait link.
    unsafe {
        let sr = c::os_arch_save_sr();
        let task = c::os_sched_get_current_task();
        if (*mu).mu_level == 0 {
            (*mu).mu_owner = task;
            (*mu).mu_prio = (*task).t_prio;
            (*task).t_lockcnt = (*task).t_lockcnt.wrapping_add(1);
            (*mu).mu_level = 1;
            c::os_arch_restore_sr(sr);
            return c::os_error_OS_OK;
        }
        let owner = (*mu).mu_owner;
        if owner == task {
            (*mu).mu_level = (*mu).mu_level.wrapping_add(1);
            c::os_arch_restore_sr(sr);
            return c::os_error_OS_OK;
        }
        if timeout == 0 {
            c::os_arch_restore_sr(sr);
            return c::os_error_OS_TIMEOUT;
        }
        if (*owner).t_prio > (*task).t_prio {
            (*owner).t_prio = (*task).t_prio;
            c::os_sched_resort(owner);
        }
        wait::insert(&raw mut (*mu).mu_head.slh_first, task);
        (&raw mut (*task).__bindgen_anon_1)
            .cast::<*mut os_mutex>()
            .write(mu);
        (*task).t_flags |= WAIT;
        c::os_sched_sleep(task, timeout);
        c::os_arch_restore_sr(sr);
        c::os_sched(null_mut());
        let sr = c::os_arch_save_sr();
        (*task).t_flags &= !WAIT;
        c::os_arch_restore_sr(sr);
        if (*mu).mu_owner == task {
            c::os_error_OS_OK
        } else {
            c::os_error_OS_TIMEOUT
        }
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mutex_pend(mu: *mut os_mutex, timeout: os_time_t) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_NOT_STARTED;
    }
    // SAFETY: Check startup before pointer validity, as required by the C API.
    unsafe {
        #[cfg(mynewt_mutex_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_MUTEX_PEND as _, mu as u32, timeout);
        let ret = if read_volatile(&raw const c::g_os_started) == 0 {
            c::os_error_OS_NOT_STARTED
        } else if mu.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            acquire(mu, timeout)
        };
        #[cfg(mynewt_mutex_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MUTEX_PEND as _, ret as u32);
        ret
    }
}

unsafe fn release(mu: *mut os_mutex) -> os_error_t {
    // SAFETY: The caller is a started task. Only the owner can change its nesting.
    // Complete priority restoration, transfer and both lock counts under the IRQ
    // mask before permitting the new owner to resume.
    unsafe {
        let current = c::os_sched_get_current_task();
        if (*mu).mu_level == 0 || (*mu).mu_owner != current {
            return c::os_error_OS_BAD_MUTEX;
        }
        if (*mu).mu_level != 1 {
            (*mu).mu_level -= 1;
            return c::os_error_OS_OK;
        }
        let sr = c::os_arch_save_sr();
        (*mu).mu_level -= 1;
        if (*current).t_prio != (*mu).mu_prio {
            (*current).t_prio = (*mu).mu_prio;
            c::os_sched_resort(current);
        }
        let waiter = (*mu).mu_head.slh_first;
        if !waiter.is_null() {
            if c::RUST_MYNEWT_ASSERTIONS != 0
                && (&raw const (*waiter).__bindgen_anon_1)
                    .cast::<*mut os_mutex>()
                    .read()
                    .is_null()
            {
                c::rust_mynewt_kernel_assert_failed();
            }
            c::os_sched_wakeup(waiter);
            (*mu).mu_level = 1;
            (*mu).mu_prio = (*waiter).t_prio;
        }
        (*mu).mu_owner = waiter;
        if !waiter.is_null() {
            (*waiter).t_lockcnt = (*waiter).t_lockcnt.wrapping_add(1);
        }
        (*current).t_lockcnt = (*current).t_lockcnt.wrapping_sub(1);
        let next = c::os_sched_next_task();
        c::os_arch_restore_sr(sr);
        if next != current {
            c::os_sched(next);
        }
        c::os_error_OS_OK
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mutex_release(mu: *mut os_mutex) -> os_error_t {
    if c::RUST_MYNEWT_SCHEDULING == 0 {
        return c::os_error_OS_NOT_STARTED;
    }
    // SAFETY: Preserve startup/argument error order and the caller's IRQ mask.
    unsafe {
        #[cfg(mynewt_mutex_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_MUTEX_RELEASE as _, mu as u32);
        let ret = if read_volatile(&raw const c::g_os_started) == 0 {
            c::os_error_OS_NOT_STARTED
        } else if mu.is_null() {
            c::os_error_OS_INVALID_PARM
        } else {
            release(mu)
        };
        #[cfg(mynewt_mutex_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MUTEX_RELEASE as _, ret as u32);
        ret
    }
}
