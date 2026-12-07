// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt event queues. Queue heads, events and callbacks have C lifetimes.
use crate::ffi as c;
use c::{os_event, os_eventq, os_time_t};
use core::ffi::{c_int, c_void};
use core::ptr::{null_mut, write_bytes};

signature!(os_eventq_init, (*mut os_eventq) -> ());
signature!(os_eventq_inited, (*const os_eventq) -> c_int);
signature!(os_eventq_put, (*mut os_eventq, *mut os_event) -> ());
signature!(os_eventq_get_no_wait, (*mut os_eventq) -> *mut os_event);
signature!(os_eventq_get, (*mut os_eventq) -> *mut os_event);
signature!(os_eventq_poll, (*mut *mut os_eventq, c_int, os_time_t) -> *mut os_event);
signature!(os_eventq_remove, (*mut os_eventq, *mut os_event) -> ());
signature!(os_eventq_run, (*mut os_eventq) -> ());
signature!(os_eventq_loop, (*mut os_eventq) -> !);
signature!(os_eventq_task_handler, (*mut c_void) -> !);
signature!(os_eventq_dflt_get, () -> *mut os_eventq);
signature!(os_eventq_designate, (*mut *mut os_eventq, *mut os_eventq, *mut os_event) -> ());

const WAIT: u8 = c::RUST_MYNEWT_EVQ_WAIT as u8;
// SAFETY: These generated C fields are integers and nullable pointers. As in the
// file-private C object, the tail is initially zero until os_eventq_init runs.
static mut MAIN: os_eventq = unsafe { core::mem::zeroed() };

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_dflt_get() -> *mut os_eventq {
    &raw mut MAIN
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_init(q: *mut os_eventq) {
    // SAFETY: Caller owns fresh writable storage. Its tail points into that same
    // object, so the initialized queue must remain at this address.
    unsafe {
        write_bytes(q, 0, 1);
        (*q).evq_list.stqh_last = &raw mut (*q).evq_list.stqh_first;
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_inited(q: *const os_eventq) -> c_int {
    // SAFETY: C passes a readable, initialized or zero-filled queue object.
    unsafe { (!(*q).evq_list.stqh_last.is_null()).into() }
}

unsafe fn unlink(q: *mut os_eventq, slot: *mut *mut os_event, ev: *mut os_event) {
    // SAFETY: The serialized slot contains ev in this queue. Repair the tail
    // before clearing membership. BSD debug trash poisons the detached next link.
    unsafe {
        let next = (*ev).ev_next.stqe_next;
        *slot = next;
        if next.is_null() {
            (*q).evq_list.stqh_last = slot;
        }
        if c::RUST_MYNEWT_TRASH != 0 {
            (*ev).ev_next.stqe_next = usize::MAX as *mut os_event;
        }
        (*ev).ev_queued = 0;
    }
}
unsafe fn pop(q: *mut os_eventq) -> *mut os_event {
    // SAFETY: The caller serializes access to this live queue as required by the API.
    unsafe {
        let slot = &raw mut (*q).evq_list.stqh_first;
        let ev = *slot;
        if !ev.is_null() {
            unlink(q, slot, ev);
        }
        ev
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_put(q: *mut os_eventq, ev: *mut os_event) {
    // SAFETY: Active queue and stable event. The single-core saved mask protects
    // global event membership, the queue's tail slot, and the sleeping TCB.
    unsafe {
        if c::RUST_MYNEWT_ASSERTIONS != 0 && (q.is_null() || os_eventq_inited(q) == 0) {
            c::rust_mynewt_kernel_assert_failed();
        }
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_EVENTQ_PUT as _, q as u32, ev as u32);
        let sr = c::os_arch_save_sr();
        let mut resched = false;
        if (*ev).ev_queued == 0 {
            (*ev).ev_queued = 1;
            (*ev).ev_next.stqe_next = null_mut();
            *(*q).evq_list.stqh_last = ev;
            (*q).evq_list.stqh_last = &raw mut (*ev).ev_next.stqe_next;
            let task = (*q).evq_task;
            if !task.is_null() {
                if (*task).t_state == c::os_task_state_OS_TASK_SLEEP as u8 {
                    c::os_sched_wakeup(task);
                    resched = true;
                }
                (*q).evq_task = null_mut();
            }
        }
        c::os_arch_restore_sr(sr);
        if resched {
            c::os_sched(null_mut());
        }
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordEndCall(c::RUST_MYNEWT_TRACE_EVENTQ_PUT as _);
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_get_no_wait(q: *mut os_eventq) -> *mut os_event {
    // SAFETY: Upstream leaves serialization to this nonblocking API's caller.
    unsafe {
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_EVENTQ_GET_NO_WAIT as _, q as u32);
        let ev = pop(q);
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_EVENTQ_GET_NO_WAIT as _, ev as u32);
        ev
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_get(q: *mut os_eventq) -> *mut os_event {
    // SAFETY: The queue and sole consuming TCB remain live while asleep. Another
    // task or ISR can cancel a posted event before we run, so recheck after each wake.
    unsafe {
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_EVENTQ_GET as _, q as u32);
        let task = c::os_sched_get_current_task();
        if (*q).evq_owner.is_null() {
            (*q).evq_owner = task;
        } else if c::RUST_MYNEWT_ASSERTIONS != 0 && (*q).evq_owner != task {
            c::rust_mynewt_kernel_assert_failed();
        }
        let mut sr = c::os_arch_save_sr();
        let ev = loop {
            let ev = pop(q);
            if !ev.is_null() {
                (*task).t_flags &= !WAIT;
                break ev;
            }
            (*q).evq_task = task;
            c::os_sched_sleep(task, c::RUST_MYNEWT_TIMEOUT_NEVER);
            (*task).t_flags |= WAIT;
            c::os_arch_restore_sr(sr);
            c::os_sched(null_mut());
            sr = c::os_arch_save_sr();
            (*q).evq_task = null_mut();
        };
        c::os_arch_restore_sr(sr);
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_EVENTQ_GET as _, ev as u32);
        #[cfg(mynewt_eventq_debug)]
        {
            (*q).evq_prev = ev;
        }
        ev
    }
}

#[cfg(mynewt_eventq_monitor)]
unsafe fn record_callback(q: *mut os_eventq, ev: *mut os_event, start: u32) {
    // SAFETY: As in os_eventq_mon_find, the consuming task owns the monitor table.
    // Fetch the current table after the callback; it can stop/change monitoring.
    unsafe {
        if (*q).evq_mon.is_null() {
            return;
        }
        for i in 0..(*q).evq_mon_elems {
            let mon = (*q).evq_mon.add(i as usize);
            if (*mon).em_ev.is_null() {
                (*mon).em_ev = ev;
                (*mon).em_cb = (*ev).ev_cb.map_or(null_mut(), |f| f as *mut c_void);
            }
            if (*mon).em_ev == ev {
                let ticks = c::os_cputime_get32().wrapping_sub(start);
                (*mon).em_cnt = (*mon).em_cnt.wrapping_add(1);
                (*mon).em_cum = (*mon).em_cum.wrapping_add(ticks);
                if (*mon).em_min == 0 {
                    (*mon).em_min = ticks;
                }
                if ticks > (*mon).em_max {
                    (*mon).em_max = ticks;
                }
                break;
            }
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_run(q: *mut os_eventq) {
    // SAFETY: Dispatch from the consumer after dequeue, with no borrow or acquired
    // mask across the C callback. With monitoring enabled the event must remain
    // readable if a new monitor slot is claimed after dispatch.
    unsafe {
        let ev = os_eventq_get(q);
        if c::RUST_MYNEWT_ASSERTIONS != 0 && (*ev).ev_cb.is_none() {
            c::rust_mynewt_kernel_assert_failed();
        }
        #[cfg(mynewt_eventq_monitor)]
        let start = c::os_cputime_get32();
        (*ev).ev_cb.expect("null event callback")(ev);
        #[cfg(mynewt_eventq_monitor)]
        record_callback(q, ev, start);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_loop(q: *mut os_eventq) -> ! {
    // SAFETY: Caller supplies the permanent queue for this consuming task.
    loop {
        unsafe { os_eventq_run(q) };
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_task_handler(arg: *mut c_void) -> ! {
    // SAFETY: The registered C task argument is its permanent event queue.
    unsafe { os_eventq_loop(arg.cast()) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_poll(
    queues: *mut *mut os_eventq,
    count: c_int,
    timeout: os_time_t,
) -> *mut os_event {
    // SAFETY: Caller keeps the array and queue objects valid across a wait. A
    // positive timeout registers one TCB on all queues. The zero-timeout path
    // never reads the current TCB or modifies any queue's waiter registration.
    unsafe {
        #[cfg(mynewt_eventq_trace)]
        if timeout == 0 {
            c::SEGGER_SYSVIEW_RecordU32x2(
                c::RUST_MYNEWT_TRACE_EVENTQ_POLL_0TIMO as _,
                *queues as u32,
                count as u32,
            );
        } else {
            c::SEGGER_SYSVIEW_RecordU32x3(
                c::RUST_MYNEWT_TRACE_EVENTQ_POLL as _,
                *queues as u32,
                count as u32,
                timeout,
            );
        }
        let sr = c::os_arch_save_sr();
        let task = if timeout == 0 {
            null_mut()
        } else {
            c::os_sched_get_current_task()
        };
        let mut ev = null_mut();
        for i in 0..count {
            let q = *queues.add(i as usize);
            ev = pop(q);
            if !ev.is_null() {
                if timeout != 0 {
                    for j in 0..i {
                        (**queues.add(j as usize)).evq_task = null_mut();
                    }
                }
                break;
            }
            if timeout != 0 {
                (*q).evq_task = task;
            }
        }
        if ev.is_null() && timeout != 0 {
            (*task).t_flags |= WAIT;
            c::os_sched_sleep(task, timeout);
            c::os_arch_restore_sr(sr);
            c::os_sched(null_mut());
            let sr = c::os_arch_save_sr();
            (*task).t_flags &= !WAIT;
            for i in 0..count {
                let q = *queues.add(i as usize);
                if ev.is_null() {
                    ev = pop(q);
                }
                (*q).evq_task = null_mut();
            }
            c::os_arch_restore_sr(sr);
        } else {
            c::os_arch_restore_sr(sr);
        }
        #[cfg(mynewt_eventq_trace)]
        {
            let id = if timeout == 0 {
                c::RUST_MYNEWT_TRACE_EVENTQ_POLL_0TIMO
            } else {
                c::RUST_MYNEWT_TRACE_EVENTQ_POLL
            };
            c::SEGGER_SYSVIEW_RecordEndCallU32(id as _, ev as u32);
        }
        ev
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_remove(q: *mut os_eventq, ev: *mut os_event) {
    // SAFETY: A queued event must belong to q. The mask makes the membership check
    // and predecessor search atomic against ISR posting. An unqueued event is a no-op.
    unsafe {
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_EVENTQ_REMOVE as _, q as u32, ev as u32);
        let sr = c::os_arch_save_sr();
        if (*ev).ev_queued != 0 {
            let mut slot = &raw mut (*q).evq_list.stqh_first;
            while *slot != ev {
                slot = &raw mut (**slot).ev_next.stqe_next;
            }
            unlink(q, slot, ev);
        } else {
            (*ev).ev_queued = 0;
        }
        c::os_arch_restore_sr(sr);
        #[cfg(mynewt_eventq_trace)]
        c::SEGGER_SYSVIEW_RecordEndCall(c::RUST_MYNEWT_TRACE_EVENTQ_REMOVE as _);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_eventq_designate(
    dst: *mut *mut os_eventq,
    q: *mut os_eventq,
    start: *mut os_event,
) {
    // SAFETY: The caller serializes reassignment of its slot. A queued startup
    // event belongs to the previous queue. Each operation preserves the caller's mask.
    unsafe {
        let previous = *dst;
        *dst = q;
        if !start.is_null() {
            if (*start).ev_queued != 0 {
                if c::RUST_MYNEWT_ASSERTIONS != 0 && previous.is_null() {
                    c::rust_mynewt_kernel_assert_failed();
                }
                os_eventq_remove(previous, start);
            }
            os_eventq_put(q, start);
        }
    }
}
