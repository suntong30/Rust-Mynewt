// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt sanity registry. The recursive OS mutex remains owned during callbacks.
use crate::{ffi as c, init::check, tick_delta};
use core::{ffi::c_int, mem::zeroed};

signature!(os_sanity_init, () -> c_int);
signature!(os_sanity_run, () -> ());
signature!(os_sanity_task_checkin, (*mut c::os_task) -> c_int);
signature!(os_sanity_check_register, (*mut c::os_sanity_check) -> c_int);
signature!(os_sanity_check_reset, (*mut c::os_sanity_check) -> c_int);
signature!(os_sanity_check_init, (*mut c::os_sanity_check) -> c_int);

// SAFETY: Zero initializes an empty SLIST and a C mutex containing nullable raw pointers.
#[unsafe(no_mangle)]
pub static mut g_os_sanity_check_list: c::rm_sanity_head = unsafe { zeroed() };
#[unsafe(no_mangle)]
pub static mut g_os_sanity_check_mu: c::os_mutex = unsafe { zeroed() };

unsafe fn lock() -> c_int {
    // SAFETY: Before startup there is one initializer. Afterwards the recursive
    // mutex may switch tasks with only raw pointers live.
    unsafe {
        if c::g_os_started == 0 {
            0
        } else {
            c::os_mutex_pend(&raw mut g_os_sanity_check_mu, u32::MAX) as c_int
        }
    }
}
unsafe fn unlock() -> c_int {
    // SAFETY: Paired with lock on the same task, including pre-start bypass.
    unsafe {
        if c::g_os_started == 0 {
            0
        } else {
            c::os_mutex_release(&raw mut g_os_sanity_check_mu) as c_int
        }
    }
}
#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_init() -> c_int {
    // SAFETY: Upstream reinitializes the mutex, preserving registry contents.
    unsafe { c::os_mutex_init(&raw mut g_os_sanity_check_mu) as c_int }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_check_init(sc: *mut c::os_sanity_check) -> c_int {
    // SAFETY: Caller owns writable storage for one unlinked check.
    unsafe {
        sc.write_bytes(0, 1);
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_check_register(sc: *mut c::os_sanity_check) -> c_int {
    // SAFETY: C keeps each registered check alive in place. The mutex serializes insertion.
    unsafe {
        let rc = lock();
        if rc != 0 {
            return rc;
        }
        (*sc).sc_next.sle_next = g_os_sanity_check_list.slh_first;
        g_os_sanity_check_list.slh_first = sc;
        unlock()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_check_reset(sc: *mut c::os_sanity_check) -> c_int {
    // SAFETY: Valid C check, serialized with the callback traversal.
    unsafe {
        let rc = lock();
        if rc != 0 {
            return rc;
        }
        (*sc).sc_checkin_last = c::os_time_get();
        unlock()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_task_checkin(mut task: *mut c::os_task) -> c_int {
    // SAFETY: C supplies a live TCB or asks for the current running TCB.
    unsafe {
        if task.is_null() {
            task = c::os_sched_get_current_task();
        }
        os_sanity_check_reset(&raw mut (*task).t_sanity_check)
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sanity_run() {
    // SAFETY: Registered storage outlives traversal, including recursive callbacks;
    // read the next link after each callback as the C SLIST_FOREACH does.
    unsafe {
        check(lock() == 0);
        let mut sc = g_os_sanity_check_list.slh_first;
        while !sc.is_null() {
            if (*sc)
                .sc_func
                .is_some_and(|callback| callback(sc, (*sc).sc_arg) == 0)
            {
                (*sc).sc_checkin_last = c::os_time_get();
            } else {
                let deadline = (*sc).sc_checkin_last.wrapping_add((*sc).sc_checkin_itvl);
                check(tick_delta(c::os_time_get(), deadline) <= 0);
            }
            sc = (*sc).sc_next.sle_next;
        }
        check(unlock() == 0);
    }
}
