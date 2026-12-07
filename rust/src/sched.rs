// SPDX-License-Identifier: Apache-2.0
//! Port of Apache Mynewt kernel/os/src/os_sched.c, baseline 5501b24b4.
//! The single-core architecture owns IRQ masking and context switches. TCBs,
//! stacks and wait objects belong to C. Queue links always point into that
//! storage or the permanent queue heads. No Rust borrow spans a switch.

use crate::{ffi as c, tick_delta};
use c::{os_error_t, os_stack_t, os_task, os_task_list, os_task_obj, os_time_t};
use core::ffi::c_int;
use core::ptr::{NonNull, null_mut, read_volatile, write_volatile};
use core::sync::atomic::{AtomicU8, Ordering::Relaxed};

const READY: u8 = c::os_task_state_OS_TASK_READY as u8;
const SLEEP: u8 = c::os_task_state_OS_TASK_SLEEP as u8;
const NO_TIMEOUT: u8 = c::RUST_MYNEWT_NO_TIMEOUT as u8;
const NEVER: os_time_t = c::RUST_MYNEWT_TIMEOUT_NEVER;
static LOCK_COUNT: AtomicU8 = AtomicU8::new(0);

#[cfg(mynewt_queue_trace)]
const fn initial_trace(line: u32) -> c::qm_trace {
    c::qm_trace {
        lastline: line as _,
        prevline: 0,
        lastfile: concat!(file!(), "\0").as_ptr().cast(),
        prevfile: core::ptr::null(),
    }
}

// SAFETY: Each unmangled symbol has one provider. Heads live at fixed ELF
// addresses. Their empty tail slot points at their own first pointer before
// sysinit, including when the first insertion is made from upstream C.
#[unsafe(no_mangle)]
pub static mut g_os_run_list: os_task_list = os_task_list {
    tqh_first: null_mut(),
    tqh_last: unsafe { &raw mut g_os_run_list.tqh_first },
    #[cfg(mynewt_queue_trace)]
    trace: initial_trace(line!()),
};
#[unsafe(no_mangle)]
pub static mut g_os_sleep_list: os_task_list = os_task_list {
    tqh_first: null_mut(),
    tqh_last: unsafe { &raw mut g_os_sleep_list.tqh_first },
    #[cfg(mynewt_queue_trace)]
    trace: initial_trace(line!()),
};
#[unsafe(no_mangle)]
pub static mut g_current_task: *mut os_task = null_mut();
#[unsafe(no_mangle)]
pub static mut g_os_last_ctx_sw_time: os_time_t = 0;

signature!(os_sched, (*mut os_task) -> ());
signature!(os_sched_ctx_sw_hook, (*mut os_task) -> ());
signature!(os_sched_get_current_task, () -> *mut os_task);
signature!(os_sched_set_current_task, (*mut os_task) -> ());
signature!(os_sched_next_task, () -> *mut os_task);
signature!(os_sched_insert, (*mut os_task) -> os_error_t);
signature!(os_sched_sleep, (*mut os_task, os_time_t) -> c_int);
signature!(os_sched_wakeup, (*mut os_task) -> c_int);
signature!(os_sched_remove, (*mut os_task) -> c_int);
signature!(os_sched_resort, (*mut os_task) -> ());
signature!(os_sched_suspend, () -> ());
signature!(os_sched_resume, () -> c_int);
signature!(os_sched_os_timer_exp, () -> ());
signature!(os_sched_wakeup_ticks, (os_time_t) -> os_time_t);

crate::tailq::tailq!(os_task, os_task_list, t_os_list);

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_insert(task: *mut os_task) -> os_error_t {
    // SAFETY: The C caller supplies a live TCB and owns its state until insertion.
    if unsafe { (*task).t_state } != READY {
        return c::os_error_OS_EINVAL;
    }
    crate::critical::with_masked(|| {
        // SAFETY: IRQ masking stabilizes the intrusive links and priorities.
        // NonNull is just a cursor, with no Rust reference into shared storage.
        let first = NonNull::new(unsafe { g_os_run_list.tqh_first });
        let priority = unsafe { (*task).t_prio };
        let before = crate::ordering::ready_insert_before(first, priority, |entry| {
            let p = entry.as_ptr();
            // SAFETY: Each cursor came from this live, masked run list.
            unsafe { ((*p).t_prio, NonNull::new((*p).t_os_list.tqe_next)) }
        });
        // SAFETY: task is unlinked and the chosen insertion point is still on this list.
        unsafe {
            insert_before(
                &raw mut g_os_run_list,
                before.map_or(null_mut(), NonNull::as_ptr),
                task,
            )
        };
    });
    c::os_error_OS_OK
}

#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_ctx_sw_hook(next: *mut os_task) {
    // SAFETY: The architecture supplies live outgoing/incoming TCBs with IRQs
    // masked. They may be the same TCB. The configured guard is within the
    // caller-supplied stack. Only individual fields are accessed.
    unsafe {
        let current = os_sched_get_current_task();
        if c::RUST_MYNEWT_STACK_CHECK != 0 && c::RUST_MYNEWT_ASSERTIONS != 0 {
            for i in 0..c::RUST_MYNEWT_STACK_GUARD as usize {
                if *(*current).t_stackbottom.add(i) != c::RUST_MYNEWT_STACK_PATTERN as os_stack_t {
                    c::rust_mynewt_sched_assert_failed();
                }
            }
        }
        (*next).t_ctx_sw_cnt = (*next).t_ctx_sw_cnt.wrapping_add(1);
        let ticks = if c::RUST_MYNEWT_CPUTIME != 0 {
            c::os_cputime_get32()
        } else {
            read_volatile(&raw const c::g_os_time)
        };
        (*current).t_run_time = (*current)
            .t_run_time
            .wrapping_add(ticks.wrapping_sub(g_os_last_ctx_sw_time));
        g_os_last_ctx_sw_time = ticks;
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_get_current_task() -> *mut os_task {
    // SAFETY: Read the pointer slot also written by the architecture. The
    // returned raw pointer carries no borrow or guarantee of list stability.
    unsafe { read_volatile(&raw const g_current_task) }
}

#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_set_current_task(task: *mut os_task) {
    // SAFETY: The port owns installation of the current TCB and its lifetime.
    unsafe { write_volatile(&raw mut g_current_task, task) }
}

#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_next_task() -> *mut os_task {
    // SAFETY: This is a snapshot. The caller masks IRQs to keep the head stable.
    unsafe { read_volatile(&raw const g_os_run_list.tqh_first) }
}

// Keep a real call boundary when every IPC caller is in the Rust archive.
// The native scheduler test and target maps can then identify this context-switch entry.
#[inline(never)]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched(mut next: *mut os_task) {
    if LOCK_COUNT.load(Relaxed) != 0 {
        return;
    }
    // SAFETY: next is null or a live C TCB. Only the saved mask value survives
    // the architecture call. Restore the previous mask, including nesting.
    unsafe {
        let sr = c::os_arch_save_sr();
        if next.is_null() {
            next = os_sched_next_task();
        }
        c::os_arch_ctx_sw(next);
        c::os_arch_restore_sr(sr);
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_suspend() {
    // SAFETY: Save/restore bracket the byte update on this single core.
    unsafe {
        let sr = c::os_arch_save_sr();
        LOCK_COUNT.store(LOCK_COUNT.load(Relaxed).wrapping_add(1), Relaxed);
        c::os_arch_restore_sr(sr);
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_resume() -> c_int {
    // SAFETY: Preserve upstream unsigned-byte underflow/overflow. Re-read
    // after scheduling, before restoring the caller's original mask.
    unsafe {
        let sr = c::os_arch_save_sr();
        let count = LOCK_COUNT.load(Relaxed).wrapping_sub(1);
        LOCK_COUNT.store(count, Relaxed);
        if count == 0 {
            os_sched(null_mut());
        }
        let result = LOCK_COUNT.load(Relaxed);
        c::os_arch_restore_sr(sr);
        result.into()
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_sleep(task: *mut os_task, ticks: os_time_t) -> c_int {
    if LOCK_COUNT.load(Relaxed) != 0 {
        return 0;
    }
    // SAFETY: Caller holds the critical section and task is on the ready list.
    // Finite equal deadlines retain insertion order. Indefinite waits trail them.
    unsafe {
        unlink(&raw mut g_os_run_list, task);
        (*task).t_state = SLEEP;
        let deadline = c::os_time_get().wrapping_add(ticks);
        (*task).t_next_wakeup = deadline;
        let mut next = null_mut();
        if ticks == NEVER {
            (*task).t_flags |= NO_TIMEOUT;
        } else {
            next = g_os_sleep_list.tqh_first;
            while !next.is_null()
                && (*next).t_flags & NO_TIMEOUT == 0
                && tick_delta((*next).t_next_wakeup, deadline) <= 0
            {
                next = (*next).t_os_list.tqe_next;
            }
        }
        insert_before(&raw mut g_os_sleep_list, next, task);
        if c::RUST_MYNEWT_SYSVIEW != 0 {
            c::rust_mynewt_sched_trace_sleep(task);
        }
    }
    0
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_remove(task: *mut os_task) -> c_int {
    // SAFETY: Caller holds IRQs masked and guarantees membership in the
    // C-owned task registry. As in STAILQ_REMOVE the tail is a pointer to
    // the last next slot, including the head's own slot for the empty list.
    unsafe {
        match (*task).t_state {
            SLEEP => unlink(&raw mut g_os_sleep_list, task),
            READY => unlink(&raw mut g_os_run_list, task),
            _ => {}
        }
        (*task).t_next_wakeup = 0;
        (*task).t_flags |= NO_TIMEOUT;
        let mut slot = &raw mut c::g_os_task_list.stqh_first;
        while *slot != task {
            slot = &raw mut (**slot).t_os_task_list.stqe_next;
        }
        let next = (*task).t_os_task_list.stqe_next;
        *slot = next;
        if next.is_null() {
            c::g_os_task_list.stqh_last = slot;
        }
        if c::RUST_MYNEWT_TRASH != 0 {
            (*task).t_os_task_list.stqe_next = usize::MAX as *mut os_task;
        }
        if c::RUST_MYNEWT_SYSVIEW != 0 {
            c::rust_mynewt_sched_trace_remove();
        }
    }
    c::os_error_OS_OK as c_int
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_wakeup(task: *mut os_task) -> c_int {
    // SAFETY: Caller excludes interrupts. A non-null union wait pointer
    // designates an object whose first field is an os_task_obj-compatible
    // SLIST containing task. Bindgen's anonymous union is pointer-sized and
    // every arm begins at the same checked offset. Access the raw slot only.
    unsafe {
        if c::RUST_MYNEWT_ASSERTIONS != 0 && (*task).t_state != SLEEP {
            c::rust_mynewt_sched_assert_failed();
        }
        let object_slot = (&raw mut (*task).__bindgen_anon_1).cast::<*mut os_task_obj>();
        let object = *object_slot;
        if !object.is_null() {
            let mut slot = &raw mut (*object).obj_head.slh_first;
            if c::RUST_MYNEWT_ASSERTIONS != 0 && (*slot).is_null() {
                c::rust_mynewt_sched_assert_failed();
            }
            while *slot != task {
                slot = &raw mut (**slot).t_obj_list.sle_next;
            }
            *slot = (*task).t_obj_list.sle_next;
            (*task).t_obj_list.sle_next = null_mut();
            *object_slot = null_mut();
        }
        (*task).t_state = READY;
        (*task).t_next_wakeup = 0;
        (*task).t_flags &= !NO_TIMEOUT;
        unlink(&raw mut g_os_sleep_list, task);
        os_sched_insert(task);
        if c::RUST_MYNEWT_SYSVIEW != 0 {
            c::rust_mynewt_sched_trace_wakeup(task);
        }
    }
    0
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_os_timer_exp() {
    // SAFETY: Match the upstream sampling point before entry. Cache the next
    // link while locked: waking a task reuses its link for the ready list.
    unsafe {
        let now = c::os_time_get();
        let sr = c::os_arch_save_sr();
        let mut task = g_os_sleep_list.tqh_first;
        while !task.is_null()
            && (*task).t_flags & NO_TIMEOUT == 0
            && tick_delta(now, (*task).t_next_wakeup) >= 0
        {
            let next = (*task).t_os_list.tqe_next;
            os_sched_wakeup(task);
            task = next;
        }
        c::os_arch_restore_sr(sr);
    }
}

#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_wakeup_ticks(now: os_time_t) -> os_time_t {
    // SAFETY: This API requires the caller to exclude interrupts. The C macro
    // adapter uses the architecture's original assertion configuration.
    unsafe {
        c::rust_mynewt_sched_assert_critical();
        let task = g_os_sleep_list.tqh_first;
        if task.is_null() || (*task).t_flags & NO_TIMEOUT != 0 {
            NEVER
        } else if tick_delta((*task).t_next_wakeup, now) >= 0 {
            (*task).t_next_wakeup.wrapping_sub(now)
        } else {
            0
        }
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_sched_resort(task: *mut os_task) {
    // SAFETY: The caller masks IRQs and READY implies ready-list membership.
    unsafe {
        if (*task).t_state == READY {
            unlink(&raw mut g_os_run_list, task);
            os_sched_insert(task);
        }
    }
}
