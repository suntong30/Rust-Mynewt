// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt callouts. The embedded event and intrusive entry stay in C-owned storage.
use crate::{ffi as c, tick_delta};
use c::{os_callout, os_callout_list, os_event_fn, os_eventq, os_time_t};
use core::ffi::{c_int, c_void};
use core::ptr::{null_mut, write_bytes};

signature!(os_callout_init, (*mut os_callout, *mut os_eventq, os_event_fn, *mut c_void) -> ());
signature!(os_callout_stop, (*mut os_callout) -> ());
signature!(os_callout_reset, (*mut os_callout, os_time_t) -> c_int);
signature!(os_callout_tick, () -> ());
signature!(os_callout_wakeup_ticks, (os_time_t) -> os_time_t);
signature!(os_callout_remaining_ticks, (*mut os_callout, os_time_t) -> os_time_t);

// SAFETY: The generated head contains only nullable pointers and, when enabled,
// integer/nullable-pointer trace metadata. Upstream os_init performs TAILQ_INIT.
#[unsafe(no_mangle)]
pub static mut g_callout_list: os_callout_list = unsafe { core::mem::zeroed() };

crate::tailq::tailq!(os_callout, os_callout_list, c_next);

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_init(
    co: *mut os_callout,
    queue: *mut os_eventq,
    callback: os_event_fn,
    arg: *mut c_void,
) {
    // SAFETY: Caller supplies a fresh unqueued, writable object. Only store the
    // optional C callback and opaque argument; no Rust ownership is acquired.
    unsafe {
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_INIT as u32, co as u32, queue as u32);
        write_bytes(co, 0, 1);
        (*co).c_ev.ev_cb = callback;
        (*co).c_ev.ev_arg = arg;
        (*co).c_evq = queue;
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordEndCall(c::RUST_MYNEWT_TRACE_INIT as u32);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_stop(co: *mut os_callout) {
    // SAFETY: c_next.tqe_prev is the public membership test. The saved mask
    // protects unlink and removal of an already posted event from its queue.
    unsafe {
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_STOP as u32, co as u32);
        let sr = c::os_arch_save_sr();
        if !(*co).c_next.tqe_prev.is_null() {
            unlink(&raw mut g_callout_list, co);
            (*co).c_next.tqe_prev = null_mut();
        }
        if !(*co).c_evq.is_null() {
            c::os_eventq_remove((*co).c_evq, &raw mut (*co).c_ev);
        }
        c::os_arch_restore_sr(sr);
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordEndCall(c::RUST_MYNEWT_TRACE_STOP as u32);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_reset(co: *mut os_callout, ticks: os_time_t) -> c_int {
    // SAFETY: A live initialized callout is required. Stop the old entry and
    // pending event within the same outer mask, preserving FIFO for equal deadlines.
    unsafe {
        if c::RUST_MYNEWT_ASSERTIONS != 0 && (*co).c_evq.is_null() {
            c::rust_mynewt_kernel_assert_failed();
        }
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_RESET as u32, co as u32, ticks);
        let rc = if ticks > i32::MAX as u32 {
            c::os_error_OS_EINVAL
        } else {
            let sr = c::os_arch_save_sr();
            os_callout_stop(co);
            let deadline = c::os_time_get().wrapping_add(ticks.max(1));
            (*co).c_ticks = deadline;
            let mut next = g_callout_list.tqh_first;
            while !next.is_null() && tick_delta(deadline, (*next).c_ticks) >= 0 {
                next = (*next).c_next.tqe_next;
            }
            insert_before(&raw mut g_callout_list, next, co);
            c::os_arch_restore_sr(sr);
            c::os_error_OS_OK
        };
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_RESET as u32, rc as u32);
        rc as c_int
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_tick() {
    // SAFETY: Sample once; detach one live entry under the mask and release before
    // dispatch. The consumer can rearm, cancel or reuse the detached storage. Read
    // the head afresh every time and never touch that entry after posting/calling.
    unsafe {
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordVoid(c::RUST_MYNEWT_TRACE_TICK as u32);
        let now = c::os_time_get();
        loop {
            let sr = c::os_arch_save_sr();
            let co = g_callout_list.tqh_first;
            if co.is_null() || tick_delta(now, (*co).c_ticks) < 0 {
                c::os_arch_restore_sr(sr);
                break;
            }
            unlink(&raw mut g_callout_list, co);
            (*co).c_next.tqe_prev = null_mut();
            c::os_arch_restore_sr(sr);
            let event = &raw mut (*co).c_ev;
            if (*co).c_evq.is_null() {
                (*event).ev_cb.expect("null direct callout callback")(event);
            } else {
                c::os_eventq_put((*co).c_evq, event);
            }
        }
        #[cfg(mynewt_callout_trace)]
        c::SEGGER_SYSVIEW_RecordEndCall(c::RUST_MYNEWT_TRACE_TICK as u32);
    }
}
fn remaining(deadline: u32, now: u32) -> u32 {
    tick_delta(deadline, now).max(0) as u32
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_wakeup_ticks(now: os_time_t) -> os_time_t {
    // SAFETY: Caller excludes interrupts; use the upstream architecture assertion.
    unsafe {
        c::rust_mynewt_sched_assert_critical();
        let co = g_callout_list.tqh_first;
        if co.is_null() {
            c::RUST_MYNEWT_TIMEOUT_NEVER
        } else {
            remaining((*co).c_ticks, now)
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_callout_remaining_ticks(
    co: *mut os_callout,
    now: os_time_t,
) -> os_time_t {
    // SAFETY: Snapshot the deadline of a live callout with the previous IRQ mask preserved.
    unsafe {
        let sr = c::os_arch_save_sr();
        let result = remaining((*co).c_ticks, now);
        c::os_arch_restore_sr(sr);
        result
    }
}
